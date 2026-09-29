import hashlib
import hmac
import json
import logging
import os
import re
import time
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

import requests
from flask import Flask, jsonify, request
from sqlalchemy import URL, bindparam, create_engine, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError


app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = int(os.getenv("MAX_REQUEST_BYTES", "1048576"))
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger(__name__)

MAX_BATCH_ROWS = int(os.getenv("MAX_BATCH_ROWS", "200"))
PRODUCT_NO_PATTERN = re.compile(r"^[0-9A-Z *().-]{1,64}$")
LOOKUP_PRODUCT_NO_PATTERN = re.compile(r"^[0-9A-Z*().-]{1,64}$")
STATUS_OPERATIONS = {
    "停用商品": "deactivate",
    "启用商品": "reactivate",
    "恢复启用商品": "reactivate",
    "deactivate": "deactivate",
    "reactivate": "reactivate",
}
FORM_PREFIX = {
    "create": "JDY_CREATE",
    "update": "JDY_UPDATE",
    "status": "JDY_STATUS",
    "low_frequency": "JDY_LOW_FREQUENCY",
    "delete": "JDY_DELETE",
}

TEXT_FIELDS = {
    "company_code": 32,
    "category_l1": 32,
    "category_l2": 64,
    "brand": 64,
    "replace_no": 128,
    "product_name_en": 500,
    "product_name_zh": 500,
    "unit": 32,
    "equipment_model": 255,
    "equipment_serial_no": 255,
    "engine_model": 255,
    "sales_order_no": 255,
    "engine_serial_no": 255,
    "origin": 128,
    "remark": 65535,
    "photo_ref": 2048,
    "video_ref": 2048,
    "hs_code": 64,
    "price_source": 255,
}
DECIMAL_FIELDS = {
    "minimum_order_qty": (True, 14, 4),
    "length_mm": (False, 14, 4),
    "width_mm": (False, 14, 4),
    "height_mm": (False, 14, 4),
    "weight_kg": (False, 13, 5),
    "volume_m3": (False, 12, 6),
    "initial_inventory_qty": (False, 14, 4),
    "reference_oem_retail_price": (False, 16, 4),
    "reference_aftermarket_retail_price": (False, 16, 4),
}
DAILY_FIELDS = (
    "category_l1", "category_l2", "brand", "replace_no",
    "product_name_en", "product_name_zh", "minimum_order_qty", "unit",
    "equipment_model", "equipment_serial_no", "engine_model",
    "sales_order_no", "engine_serial_no", "origin", "remark",
)
LOW_FREQUENCY_FIELDS = (
    "company_code", "photo_ref", "video_ref", "length_mm", "width_mm",
    "height_mm", "weight_kg", "volume_m3", "hs_code",
    "initial_inventory_qty", "reference_oem_retail_price",
    "reference_aftermarket_retail_price", "price_snapshot_at", "price_source",
)
PRODUCT_COLUMNS = (
    "product_id", "company_code", "category_l1", "category_l2", "brand",
    "product_no", "replace_no", "product_name_en", "product_name_zh",
    "minimum_order_qty", "unit", "equipment_model", "equipment_serial_no",
    "engine_model", "sales_order_no", "engine_serial_no", "origin", "remark",
    "photo_ref", "video_ref", "length_mm", "width_mm", "height_mm",
    "weight_kg", "volume_m3", "hs_code", "initial_inventory_qty",
    "reference_oem_retail_price", "reference_aftermarket_retail_price",
    "price_snapshot_at", "price_source", "is_duplicate_product_no",
    "product_status", "version", "created_at", "updated_at",
)
SALES_FIELDS = (
    "product_id", "product_no", "brand", "product_name_en", "product_name_zh",
    "category_l1", "category_l2", "replace_no", "unit", "minimum_order_qty",
)
BATCH_LOOKUP_FIELDS = (
    "product_id", "product_no", "brand", "product_name_en", "product_name_zh",
    "category_l1", "category_l2", "replace_no", "unit",
)


class BatchBusinessError(Exception):
    def __init__(self, errors):
        self.errors = errors
        super().__init__("; ".join(errors))


class ConfigurationError(Exception):
    pass


class InfrastructureError(Exception):
    pass


def build_engine(role, pool_size=2, max_overflow=2):
    username = os.getenv(f"{role}_DB_USER", "")
    password = os.getenv(f"{role}_DB_PASSWORD", "")
    required = {
        "DB_HOST": os.getenv("DB_HOST", ""),
        "DB_NAME": os.getenv("DB_NAME", ""),
        f"{role}_DB_USER": username,
        f"{role}_DB_PASSWORD": password,
    }
    missing = [name for name, value in required.items() if not value]
    if missing:
        raise ConfigurationError("数据库配置缺失：" + ", ".join(missing))
    url = URL.create(
        "mysql+pymysql", username=username, password=password,
        host=required["DB_HOST"], port=int(os.getenv("DB_PORT", "3306")),
        database=required["DB_NAME"],
    )
    return create_engine(
        url, pool_pre_ping=True, pool_recycle=300, pool_size=pool_size,
        max_overflow=max_overflow, pool_timeout=2,
        connect_args={"connect_timeout": 3, "read_timeout": 5,
                      "write_timeout": 5, "charset": "utf8mb4"},
    )


read_engine = build_engine("READ", 2, 3)
write_engine = build_engine("WRITE", 2, 3)
delete_engine = build_engine("DELETE", 1, 1)


def json_safe(value):
    if isinstance(value, dict):
        return {key: json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value


def dump_json(value):
    return json.dumps(json_safe(value), ensure_ascii=False, separators=(",", ":"))


def json_response(success, message="", status_code=200, **extra):
    return jsonify({"success": success, "message": message, **extra}), status_code


def normalize_text(value, label, max_length, required=False):
    if value is None:
        result = ""
    elif isinstance(value, str):
        result = value.strip()
    else:
        raise ValueError(f"{label}必须是文本")
    if required and not result:
        raise ValueError(f"{label}不能为空")
    if len(result) > max_length:
        raise ValueError(f"{label}长度不能超过{max_length}个字符")
    return result or None


def normalize_product_no(value):
    product_no = normalize_text(value, "Product No", 64, True)
    if not PRODUCT_NO_PATTERN.fullmatch(product_no):
        raise ValueError("Product No只能包含大写字母、数字、半角空格、-、*、()和.，长度1～64")
    return product_no


def compact_product_no(value):
    """Remove every Unicode whitespace character without changing other characters."""
    return "".join(character for character in str(value or "") if not character.isspace())


def normalize_lookup_product_no(value):
    raw_product_no = normalize_text(value, "Product No", 128, True)
    compact = compact_product_no(raw_product_no)
    if not LOOKUP_PRODUCT_NO_PATTERN.fullmatch(compact):
        raise ValueError("Product No只能包含大写字母、数字、空格、-、*、()和.，去空格后长度1～64")
    return raw_product_no, compact


def product_no_search_values(product_no):
    compact = compact_product_no(product_no)
    return {
        "product_no_compact": compact,
        "product_no_no_hyphen": compact.replace("-", ""),
        "product_no_reverse": compact[::-1],
        "product_no_inner": compact[1:-1] if len(compact) >= 2 else "",
    }


def normalize_positive_int(value, label):
    try:
        result = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label}必须是正整数") from exc
    if result < 1:
        raise ValueError(f"{label}必须是正整数")
    return result


def normalize_decimal(value, label, strictly_positive=False, integer_digits=16, scale=4):
    if value in (None, ""):
        return None
    try:
        result = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{label}必须是数字") from exc
    if not result.is_finite() or result < 0 or (strictly_positive and result <= 0):
        raise ValueError(f"{label}必须{'大于0' if strictly_positive else '为非负数'}")
    if result >= Decimal(10) ** integer_digits:
        raise ValueError(f"{label}数值过大")
    fractional_digits = max(0, -result.as_tuple().exponent)
    if fractional_digits > scale:
        raise ValueError(f"{label}最多允许{scale}位小数")
    return result


def normalize_date(value, label):
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        normalized = value.strip()
        try:
            return date.fromisoformat(normalized)
        except ValueError:
            try:
                return datetime.fromisoformat(normalized.replace("Z", "+00:00")).date()
            except ValueError as exc:
                raise ValueError(f"{label}必须为YYYY-MM-DD") from exc
    raise ValueError(f"{label}必须为YYYY-MM-DD")


def normalize_bool(value, label):
    if isinstance(value, bool):
        return value
    if value in (1, "1", "true", "True", "是", "已勾选"):
        return True
    if value in (0, "0", "false", "False", "否", None, ""):
        return False
    raise ValueError(f"{label}格式无效")


def check_read_token():
    expected = os.getenv("READ_API_TOKEN", "")
    supplied = request.headers.get("Authorization", "")
    scheme, separator, token = supplied.partition(" ")
    if len(expected) < 32:
        return json_response(False, "查询接口尚未配置认证信息", 503)
    if not separator or scheme.lower() != "bearer" or not hmac.compare_digest(token, expected):
        return json_response(False, "未授权访问", 401)
    return None


def make_signature(nonce, payload, secret, timestamp):
    return hashlib.sha1(f"{nonce}:{payload}:{secret}:{timestamp}".encode()).hexdigest()


def verify_jdy_webhook(secret_name):
    secret = os.getenv(secret_name, "")
    nonce = request.args.get("nonce", "")
    timestamp = request.args.get("timestamp", "")
    signature = request.headers.get("X-JDY-Signature", "")
    deliver_id = request.headers.get("X-JDY-DeliverId", "")
    if not secret:
        return None, None, json_response(False, "Webhook认证信息尚未配置", 503)
    if not all((nonce, timestamp, signature, deliver_id)) or len(deliver_id) > 128:
        return None, None, json_response(False, "Webhook认证参数不完整", 401)
    try:
        if abs(int(time.time()) - int(timestamp)) > int(os.getenv("JDY_MAX_CLOCK_SKEW_SECONDS", "900")):
            raise ValueError
    except ValueError:
        return None, None, json_response(False, "Webhook时间戳无效或已过期", 401)
    payload = request.get_data(cache=True, as_text=True)
    expected = make_signature(nonce, payload, secret, timestamp)
    if not hmac.compare_digest(signature.removeprefix("sha1="), expected):
        return None, None, json_response(False, "Webhook签名验证失败", 401)
    try:
        body = json.loads(payload)
    except json.JSONDecodeError:
        return None, None, json_response(False, "请求体不是有效JSON", 400)
    if not isinstance(body, dict):
        return None, None, json_response(False, "请求体必须是JSON对象", 400)
    return body, deliver_id, None


def unwrap(value):
    return value.get("value") if isinstance(value, dict) and "value" in value else value


def mapped_value(container, mapping, logical_name):
    widget = mapping.get(logical_name)
    if widget and widget in container:
        return unwrap(container[widget])
    return unwrap(container.get(logical_name))


def default_mapping(form_name):
    identity = {"product_id": "product_id", "product_no": "product_no", "version": "version"}
    if form_name == "create":
        row = {"product_no": "product_no", **{field: field for field in DAILY_FIELDS}}
        main = {}
    elif form_name == "update":
        row = {**identity, **{field: field for field in DAILY_FIELDS}}
        main = {}
    elif form_name == "status":
        row, main = identity, {"operation": "operation", "operation_reason": "operation_reason"}
    elif form_name == "low_frequency":
        row = {**identity, **{field: field for field in LOW_FREQUENCY_FIELDS}}
        main = {}
    else:
        row = identity
        main = {"delete_reason": "delete_reason", "confirm_text": "confirm_text"}
    return {"subform": "items", "main": main, "row": row}


def load_mapping_file():
    path = Path(os.getenv("JDY_MAPPING_FILE", "").strip() or Path(__file__).with_name("jdy_form_mappings.json"))
    if not path.is_file():
        return {}
    try:
        if path.stat().st_size > 65536:
            raise ConfigurationError("简道云字段映射文件不能超过64KB")
        content = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ConfigurationError("简道云字段映射文件无法读取或不是有效JSON") from exc
    if not isinstance(content, dict):
        raise ConfigurationError("简道云字段映射文件根节点必须是JSON对象")
    return content


def configured_mapping(form_name, mapping_type, env_name):
    raw = os.getenv(env_name, "").strip()
    if raw:
        try:
            return json.loads(raw), env_name
        except json.JSONDecodeError as exc:
            raise ConfigurationError(f"{env_name}不是有效JSON") from exc
    form_config = load_mapping_file().get(form_name, {})
    if isinstance(form_config, dict) and mapping_type in form_config:
        return form_config[mapping_type], f"字段映射文件.{form_name}.{mapping_type}"
    return None, env_name


def load_form_mapping(form_name):
    env_name = f"{FORM_PREFIX[form_name]}_FORM_MAP"
    mapping, source_name = configured_mapping(form_name, "form", env_name)
    if mapping is None:
        return default_mapping(form_name)
    if not isinstance(mapping, dict) or not isinstance(mapping.get("subform"), str):
        raise ConfigurationError(f"{source_name}结构无效")
    if not isinstance(mapping.get("main"), dict) or not isinstance(mapping.get("row"), dict):
        raise ConfigurationError(f"{source_name}结构无效")
    expected = default_mapping(form_name)
    missing_main = set(expected["main"]) - set(mapping["main"])
    missing_row = set(expected["row"]) - set(mapping["row"])
    if missing_main or missing_row:
        raise ConfigurationError(
            f"{source_name}缺少字段：" + ", ".join(sorted(missing_main | missing_row))
        )
    widget_ids = [mapping["subform"], *mapping["main"].values(), *mapping["row"].values()]
    if any(not isinstance(widget_id, str) or not widget_id.strip() for widget_id in widget_ids):
        raise ConfigurationError(f"{source_name}中的字段ID必须是非空字符串")
    if len(widget_ids) != len(set(widget_ids)):
        raise ConfigurationError(f"{source_name}中的字段ID不能重复")
    return mapping


def normalize_field(field, value):
    if field in TEXT_FIELDS:
        return normalize_text(value, field, TEXT_FIELDS[field], field in {"category_l1", "category_l2", "brand", "product_name_zh", "unit"})
    if field in DECIMAL_FIELDS:
        strictly_positive, integer_digits, scale = DECIMAL_FIELDS[field]
        return normalize_decimal(value, field, strictly_positive, integer_digits, scale)
    if field == "price_snapshot_at":
        return normalize_date(value, field)
    return value


def parse_batch_payload(data, form_name, mapping):
    if not isinstance(data, dict):
        raise BatchBusinessError(["Webhook缺少data对象"])
    source_data_id = str(unwrap(data.get("_id") or data.get("data_id") or ""))[:128]
    if not source_data_id:
        raise BatchBusinessError(["申请单数据ID不能为空"])
    main = mapping["main"]
    operation = form_name
    reason = ""
    try:
        if form_name == "status":
            operation = STATUS_OPERATIONS.get(str(mapped_value(data, main, "operation") or "").strip())
            if not operation:
                raise BatchBusinessError(["操作类型必须是停用商品或启用商品"])
            reason = normalize_text(mapped_value(data, main, "operation_reason"), "操作原因", 1000, True)
        elif form_name == "delete":
            reason = normalize_text(mapped_value(data, main, "delete_reason"), "申请说明", 1000, True)
            confirm = normalize_text(mapped_value(data, main, "confirm_text"), "确认文字", 32, True)
            if confirm != "确认永久删除":
                raise BatchBusinessError(["确认文字必须为“确认永久删除”"])
    except ValueError as exc:
        raise BatchBusinessError([str(exc)]) from exc
    raw_rows = mapped_value(data, {"items": mapping["subform"]}, "items") or []
    if not isinstance(raw_rows, list):
        raise BatchBusinessError(["子表单数据格式无效"])
    if not 1 <= len(raw_rows) <= MAX_BATCH_ROWS:
        raise BatchBusinessError([f"子表单必须为1～{MAX_BATCH_ROWS}行"])
    rows, errors, seen = [], [], {}
    for row_no, raw_row in enumerate(raw_rows, 1):
        prefix = f"第{row_no}行"
        row = {"row_no": row_no}
        try:
            if not isinstance(raw_row, dict):
                raise ValueError("行数据格式无效")
            for logical in mapping["row"]:
                row[logical] = mapped_value(raw_row, mapping["row"], logical)
            row["product_no"] = normalize_product_no(row.get("product_no"))
            if form_name != "create":
                row["product_id"] = normalize_positive_int(row.get("product_id"), "Product ID")
                row["version"] = normalize_positive_int(row.get("version"), "版本号")
            fields = DAILY_FIELDS if form_name in {"create", "update"} else LOW_FREQUENCY_FIELDS if form_name == "low_frequency" else ()
            for field in fields:
                row[field] = normalize_field(field, row.get(field))
            key = ((row.get("brand"), row["product_no"]) if form_name == "create" else row.get("product_id"))
            if key in seen:
                raise ValueError(f"与第{seen[key]}行重复")
            seen[key] = row_no
        except (ValueError, BatchBusinessError) as exc:
            errors.append(f"{prefix}：{exc}")
        rows.append(row)
    if errors:
        raise BatchBusinessError(errors)
    return {"source_data_id": source_data_id, "action": form_name,
            "operation": operation, "operation_reason": reason, "rows": rows}


def get_operator(data):
    value = data.get("creator") or data.get("updater") or data.get("submitter") or ""
    if isinstance(value, dict):
        value = value.get("username") or value.get("name") or value.get("_id") or ""
    return str(value)[:128]


def product_select_statement(include_inactive, for_update=False, by_ids=False, by_brand=False,
                             expected_status=None, exact_product_no=False):
    columns = ", ".join(f"`{column}`" for column in PRODUCT_COLUMNS)
    product_no_column = "product_no" if exact_product_no else "product_no_compact"
    where = "product_id IN :values" if by_ids else f"{product_no_column} = :product_no"
    brand_filter = " AND brand = :brand" if by_brand and not by_ids else ""
    if expected_status:
        status = " AND product_status = :expected_status"
    else:
        status = "" if include_inactive else " AND product_status = 'active'"
    lock = " FOR UPDATE" if for_update else ""
    sql = f"SELECT {columns} FROM product_archive WHERE {where}{brand_filter}{status} ORDER BY product_no, brand, product_id{lock}"
    statement = text(sql)
    return statement.bindparams(bindparam("values", expanding=True)) if by_ids else statement


def fetch_lookup_rows(connection, product_no, brand=None, include_inactive=False,
                      expected_status=None, exact_product_no=False):
    parameters = {"product_no": product_no if exact_product_no else compact_product_no(product_no)}
    if brand:
        parameters["brand"] = brand
    if expected_status:
        parameters["expected_status"] = expected_status
    rows = connection.execute(
        product_select_statement(include_inactive, by_brand=bool(brand),
                                 expected_status=expected_status,
                                 exact_product_no=exact_product_no), parameters
    ).mappings().all()
    return [dict(row) for row in rows]


def lookup_rows(product_no, brand, include_inactive, expected_status=None):
    with read_engine.connect() as connection:
        rows = fetch_lookup_rows(connection, product_no, brand, include_inactive,
                                 expected_status)
    return json_safe(rows)


def business_key_lookup_rows(product_no, brand):
    with read_engine.connect() as connection:
        rows = fetch_lookup_rows(connection, product_no, brand, True, None, True)
    return json_safe(rows)


APPROXIMATE_MATCH_HINTS = {
    1: "仅连字符存在差异",
    2: "正式零件号前缀多1位",
    3: "正式零件号后缀多1位",
    4: "正式零件号前缀多2位",
    5: "正式零件号后缀多2位",
    6: "正式零件号前后各多1位",
}


def approximate_product_select_statement():
    columns = ", ".join(f"p.`{column}`" for column in PRODUCT_COLUMNS)
    return text(
        "WITH matches AS ("
        " SELECT product_no,1 AS match_priority FROM product_archive"
        " WHERE product_status='active' AND product_no_no_hyphen=:query_no_hyphen"
        " AND product_no_compact<>:query_compact"
        " UNION ALL"
        " SELECT product_no,CASE CHAR_LENGTH(product_no_compact)-:query_length WHEN 1 THEN 3 ELSE 5 END"
        " FROM product_archive WHERE product_status='active'"
        " AND product_no_compact LIKE :query_prefix"
        " AND CHAR_LENGTH(product_no_compact) BETWEEN :query_length+1 AND :query_length+2"
        " UNION ALL"
        " SELECT product_no,CASE CHAR_LENGTH(product_no_compact)-:query_length WHEN 1 THEN 2 ELSE 4 END"
        " FROM product_archive WHERE product_status='active'"
        " AND product_no_reverse LIKE :query_reverse_prefix"
        " AND CHAR_LENGTH(product_no_compact) BETWEEN :query_length+1 AND :query_length+2"
        " UNION ALL"
        " SELECT product_no,6 FROM product_archive WHERE product_status='active'"
        " AND product_no_inner=:query_compact"
        " AND CHAR_LENGTH(product_no_compact)=:query_length+2"
        "), top_candidates AS ("
        " SELECT product_no,MIN(match_priority) AS match_priority FROM matches"
        " GROUP BY product_no ORDER BY match_priority,product_no LIMIT 3"
        ") SELECT " + columns + ",c.match_priority FROM top_candidates c"
        " JOIN product_archive p ON p.product_no=c.product_no"
        " WHERE p.product_status='active'"
        " ORDER BY c.match_priority,p.product_no,p.brand,p.product_id"
    )


def fetch_approximate_lookup_rows(connection, product_no):
    search = product_no_search_values(product_no)
    query_length = len(search["product_no_compact"])
    if query_length < 2:
        return []
    rows = connection.execute(approximate_product_select_statement(), {
        "query_compact": search["product_no_compact"],
        "query_no_hyphen": search["product_no_no_hyphen"],
        "query_prefix": search["product_no_compact"] + "%",
        "query_reverse_prefix": search["product_no_reverse"] + "%",
        "query_length": query_length,
    }).mappings().all()
    return [dict(row) for row in rows]


def approximate_lookup_rows(product_no):
    with read_engine.connect() as connection:
        rows = fetch_approximate_lookup_rows(connection, product_no)
    return json_safe(rows)


def approximate_lookup_payload(rows, product_no):
    candidates_by_product_no = {}
    for row in rows:
        candidate = candidates_by_product_no.setdefault(row["product_no"], {
            "product_no": row["product_no"], "brands": [], "product_names_zh": [],
            "units": [], "match_priority": row["match_priority"],
            "match_hint": APPROXIMATE_MATCH_HINTS[row["match_priority"]],
        })
        for source, target in (("brand", "brands"), ("product_name_zh", "product_names_zh"),
                               ("unit", "units")):
            value = row.get(source)
            if value and value not in candidate[target]:
                candidate[target].append(value)
    candidates = []
    lines = []
    for index, candidate in enumerate(candidates_by_product_no.values(), 1):
        item = {
            "product_no": candidate["product_no"],
            "brand": "、".join(candidate["brands"]),
            "product_name_zh": "、".join(candidate["product_names_zh"]),
            "unit": "、".join(candidate["units"]),
            "match_hint": candidate["match_hint"],
        }
        candidates.append(item)
        lines.append(
            f"{index}. {item['product_no']}｜{item['brand']}｜{item['product_name_zh']}｜"
            f"{item['unit']}｜{item['match_hint']}"
        )
    return {
        "found": False, "match_count": 0, "query_validation": 1,
        "requires_brand": False, "candidates": [],
        "data": {field: None for field in SALES_FIELDS},
        "product_no": product_no,
        "query_hint": "未精确命中，请复制候选正式零件号重新查询",
        "approximate_candidate_count": len(candidates),
        "approximate_candidates": candidates,
        "approximate_candidates_text": "\n".join(lines),
    }


def lookup_payload(rows, product_no, include_inactive, brand=None, operation=None):
    count = len(rows)
    candidates = [
        {"brand": row["brand"], "product_name_zh": row["product_name_zh"],
         "product_status": row["product_status"]}
        for row in rows
    ] if count > 1 else []
    fields = PRODUCT_COLUMNS if include_inactive else SALES_FIELDS
    data = {field: None for field in fields}
    if count >= 1:
        data = {field: rows[0].get(field) for field in fields}
    if count == 0:
        if operation == "停用商品":
            query_hint = "停用商品操作只能查询当前状态为“已启用”的商品"
        elif operation == "启用商品":
            query_hint = "启用商品操作只能查询当前状态为“已停用”的商品"
        elif brand:
            query_hint = "品牌错误，请点击零件号，再重新选择候选品牌"
        else:
            query_hint = "未找到该商品"
    elif count == 1:
        query_hint = "查询成功，已锁定商品"
    else:
        candidate_brands = "、".join(dict.fromkeys(row["brand"] for row in rows))
        query_hint = f"同件号候选品牌：{candidate_brands}"
    return {"found": count > 0, "match_count": count,
            "query_validation": 0 if count == 1 else 1,
            "requires_brand": count > 1, "candidates": candidates, "data": data,
            "product_no": product_no, "query_hint": query_hint,
            "approximate_candidate_count": 0, "approximate_candidates": [],
            "approximate_candidates_text": ""}


def batch_product_select_statement():
    columns = ", ".join(f"`{column}`" for column in SALES_FIELDS)
    return text(
        f"SELECT {columns} FROM product_archive "
        "WHERE product_no IN :values AND product_status = 'active' "
        "ORDER BY product_no, brand, product_id"
    ).bindparams(bindparam("values", expanding=True))


def parse_batch_lookup_request(payload):
    if not isinstance(payload, dict):
        raise ValueError("请求体必须是JSON对象")
    if "rows" in payload:
        raw_rows = payload.get("rows")
        if not isinstance(raw_rows, list):
            raise ValueError("rows必须是数组")
        if any(not isinstance(row, dict) for row in raw_rows):
            raise ValueError("rows中每一项必须是对象")
        request_rows = [
            {"product_no": row.get("product_no"), "brand": row.get("brand")}
            for row in raw_rows
        ]
    else:
        product_nos = payload.get("product_nos")
        brands = payload.get("brands")
        if not isinstance(product_nos, list):
            raise ValueError("product_nos必须是数组")
        if brands is None:
            brands = [None] * len(product_nos)
        if not isinstance(brands, list):
            raise ValueError("brands必须是数组")
        if len(brands) != len(product_nos):
            raise ValueError("brands与product_nos行数必须一致")
        request_rows = [
            {"product_no": product_no, "brand": brands[index]}
            for index, product_no in enumerate(product_nos)
        ]
    if not request_rows:
        raise ValueError("至少需要1行查询数据")
    if len(request_rows) > MAX_BATCH_ROWS:
        raise ValueError(f"一次最多查询{MAX_BATCH_ROWS}行")
    return request_rows


def normalize_batch_lookup_rows(request_rows):
    normalized = []
    for index, row in enumerate(request_rows, 1):
        raw_product_no = row.get("product_no")
        raw_brand = row.get("brand")
        item = {
            "row_no": index,
            "query_product_no": "" if raw_product_no is None else str(raw_product_no),
            "product_no": None,
            "brand": None,
            "input_error": None,
        }
        try:
            item["product_no"] = normalize_product_no(raw_product_no)
            item["brand"] = normalize_text(raw_brand, "品牌", 64, False)
        except ValueError as exc:
            message = str(exc)
            if message.startswith("Product No只能包含"):
                message = "Product No格式错误，只能使用数字、大写字母、-、空格、*、()或."
            item["input_error"] = message
        normalized.append(item)
    return normalized


def fetch_batch_lookup_rows(connection, product_nos):
    if not product_nos:
        return []
    rows = connection.execute(
        batch_product_select_statement(), {"values": sorted(set(product_nos))}
    ).mappings().all()
    return [dict(row) for row in rows]


def batch_lookup_rows(product_nos):
    with read_engine.connect() as connection:
        rows = fetch_batch_lookup_rows(connection, product_nos)
    return json_safe(rows)


def batch_lookup_result_rows(request_rows, database_rows):
    rows_by_product_no = {}
    for row in database_rows:
        rows_by_product_no.setdefault(row["product_no"], []).append(row)

    results = []
    for request_row in request_rows:
        matches = rows_by_product_no.get(request_row["product_no"], [])
        selected_brand = request_row["brand"]
        if selected_brand:
            matches = [row for row in matches if row.get("brand") == selected_brand]

        result = {
            "row_no": request_row["row_no"],
            "query_product_no": request_row["query_product_no"],
            "query_hint": "",
            "match_count": len(matches),
            "query_validation": 1,
            "requires_brand": False,
            "candidate_brands": [],
            "candidate_brands_text": "",
        }
        result.update({field: None for field in BATCH_LOOKUP_FIELDS})

        if request_row["input_error"]:
            result["match_count"] = 0
            result["query_hint"] = request_row["input_error"]
        elif len(matches) == 1:
            result["query_validation"] = 0
            result["query_hint"] = "查询成功，已锁定商品"
            result.update({field: matches[0].get(field) for field in BATCH_LOOKUP_FIELDS})
        elif len(matches) > 1:
            brands = list(dict.fromkeys(row.get("brand") for row in matches if row.get("brand")))
            result["requires_brand"] = True
            result["candidate_brands"] = brands
            result["candidate_brands_text"] = "、".join(brands)
            result["query_hint"] = f"同件号候选品牌：{result['candidate_brands_text']}"
        elif selected_brand:
            result["query_hint"] = "品牌错误，请重新选择候选品牌后查询"
        else:
            result["query_hint"] = "未找到该商品"
        results.append(result)
    return results


def fetch_products_for_update(connection, batch):
    if batch["action"] == "create":
        product_nos = sorted({row["product_no"] for row in batch["rows"]})
        statement = text(
            "SELECT " + ", ".join(f"`{c}`" for c in PRODUCT_COLUMNS) +
            " FROM product_archive WHERE product_no IN :values ORDER BY product_no, brand, product_id FOR UPDATE"
        ).bindparams(bindparam("values", expanding=True))
        rows = connection.execute(statement, {"values": product_nos}).mappings().all()
    else:
        ids = sorted({row["product_id"] for row in batch["rows"]})
        # Product No is immutable. Discover it without a lock, then acquire all locks
        # in the same Product No/brand/product_id order for every batch. The locked
        # result is revalidated below, so a concurrent delete or update is still safe.
        selected = connection.execute(product_select_statement(True, False, True), {"values": ids}).mappings().all()
        product_nos = sorted({row["product_no"] for row in selected})
        if product_nos:
            statement = text(
                "SELECT " + ", ".join(f"`{c}`" for c in PRODUCT_COLUMNS) +
                " FROM product_archive WHERE product_no IN :values "
                "ORDER BY product_no, brand, product_id FOR UPDATE"
            ).bindparams(bindparam("values", expanding=True))
            rows = connection.execute(statement, {"values": product_nos}).mappings().all()
        else:
            rows = []
    return [dict(row) for row in rows]


def validate_database_state(batch, current_rows):
    errors = []
    by_id = {row["product_id"]: row for row in current_rows}
    by_key = {(row["brand"], row["product_no"]): row for row in current_rows}
    for row in batch["rows"]:
        prefix = f"第{row['row_no']}行"
        if batch["action"] == "create":
            current = by_key.get((row["brand"], row["product_no"]))
            if current:
                errors.append(f"{prefix}：该品牌和Product No已存在" + ("且已停用" if current["product_status"] == "inactive" else ""))
            continue
        current = by_id.get(row["product_id"])
        if not current:
            errors.append(f"{prefix}：商品不存在或已被永久删除")
            continue
        if current["product_no"] != row["product_no"]:
            errors.append(f"{prefix}：Product No与查询结果不一致")
            continue
        if current["version"] != row["version"]:
            errors.append(f"{prefix}：商品已被其他人修改，请重新查询")
            continue
        if batch["action"] == "update":
            conflict = by_key.get((row["brand"], row["product_no"]))
            if conflict and conflict["product_id"] != current["product_id"]:
                errors.append(f"{prefix}：修改后的品牌和Product No已存在")
        elif batch["action"] == "status":
            expected = "inactive" if batch["operation"] == "reactivate" else "active"
            if current["product_status"] != expected:
                errors.append(f"{prefix}：商品当前状态不允许该操作")
    return errors


def event_result(row):
    if row["status"] == "processing":
        raise InfrastructureError("相同投递正在处理中")
    if row.get("result_payload"):
        result = json.loads(row["result_payload"])
    else:
        result = {"success": row["status"] == "success", "count": row.get("success_count", 0),
                  "errors": [row["error_message"]] if row.get("error_message") else []}
    result.update({"duplicate": True, "callback_completed": bool(row.get("callback_completed_at"))})
    return result


def claim_event(connection, deliver_id, batch, payload):
    existing = connection.execute(text(
        "SELECT status, success_count, result_payload, error_message, callback_completed_at "
        "FROM product_sync_events WHERE deliver_id=:deliver_id FOR UPDATE"
    ), {"deliver_id": deliver_id}).mappings().first()
    if existing:
        return event_result(dict(existing))
    connection.execute(text(
        "INSERT INTO product_sync_events (deliver_id,action,source_form,source_data_id,status,row_count,request_payload) "
        "VALUES (:deliver_id,:action,:source_form,:source_data_id,'processing',:row_count,:payload)"
    ), {"deliver_id": deliver_id, "action": batch["operation"], "source_form": batch["action"],
        "source_data_id": batch["source_data_id"], "row_count": len(batch["rows"]),
        "payload": dump_json(payload)})
    return None


def finish_event(connection, deliver_id, result):
    connection.execute(text(
        "UPDATE product_sync_events SET status=:status,success_count=:count,result_payload=:result,"
        "error_message=:error,db_committed_at=IF(:status='success',CURRENT_TIMESTAMP(6),NULL),"
        "processed_at=CURRENT_TIMESTAMP(6) WHERE deliver_id=:deliver_id"
    ), {"deliver_id": deliver_id, "status": "success" if result["success"] else "failed",
        "count": result["count"], "result": dump_json(result),
        "error": "\n".join(result["errors"])[:2000] if result["errors"] else None})


def insert_change_log(connection, deliver_id, product_id, action, before, after, reason, operator):
    before_version = before.get("version") if before else None
    after_version = after.get("version") if after else None
    keys = set((before or {}).keys()) | set((after or {}).keys())
    changed = sorted(key for key in keys if (before or {}).get(key) != (after or {}).get(key))
    connection.execute(text(
        "INSERT INTO product_change_logs (deliver_id,product_id,action,version_before,version_after,"
        "changed_fields,before_data,after_data,change_reason,operator) "
        "VALUES (:deliver_id,:product_id,:action,:before_version,:after_version,:changed,:before,:after,:reason,:operator)"
    ), {"deliver_id": deliver_id, "product_id": product_id, "action": action,
        "before_version": before_version, "after_version": after_version,
        "changed": dump_json(changed), "before": dump_json(before) if before else None,
        "after": dump_json(after) if after else None, "reason": reason, "operator": operator})


def fetch_product_by_id(connection, product_id):
    row = connection.execute(text(
        "SELECT " + ", ".join(f"`{c}`" for c in PRODUCT_COLUMNS) +
        " FROM product_archive WHERE product_id=:product_id"
    ), {"product_id": product_id}).mappings().first()
    return dict(row) if row else None


def recalculate_duplicate_flags(connection, product_nos, deliver_id, operator):
    for product_no in sorted(set(product_nos)):
        before_rows = connection.execute(text(
            "SELECT " + ", ".join(f"`{c}`" for c in PRODUCT_COLUMNS) +
            " FROM product_archive WHERE product_no=:product_no ORDER BY product_id"
        ), {"product_no": product_no}).mappings().all()
        before_by_id = {row["product_id"]: dict(row) for row in before_rows}
        connection.execute(text(
            "UPDATE product_archive SET is_duplicate_product_no=("
            "SELECT duplicate_flag FROM (SELECT (COUNT(*)>1) duplicate_flag FROM product_archive WHERE product_no=:product_no) c"
            ") WHERE product_no=:product_no"
        ), {"product_no": product_no})
        after_rows = connection.execute(text(
            "SELECT " + ", ".join(f"`{c}`" for c in PRODUCT_COLUMNS) +
            " FROM product_archive WHERE product_no=:product_no ORDER BY product_id"
        ), {"product_no": product_no}).mappings().all()
        for raw_after in after_rows:
            after = dict(raw_after)
            before = before_by_id.get(after["product_id"])
            if before and before["is_duplicate_product_no"] != after["is_duplicate_product_no"]:
                insert_change_log(connection, deliver_id, after["product_id"],
                                  "duplicate_flag_recalculate", before, after, None, operator)


def execute_mutations(connection, batch, deliver_id, operator, current_rows):
    current_by_id = {row["product_id"]: row for row in current_rows}
    affected, output = [], []
    for row in batch["rows"]:
        action = batch["action"]
        if action == "create":
            search_values = product_no_search_values(row["product_no"])
            columns = ["product_no", *search_values, *DAILY_FIELDS, "product_status", "version", "source_form",
                       "source_data_id", "last_deliver_id", "created_by", "updated_by"]
            values = {field: row.get(field) for field in ["product_no", *DAILY_FIELDS]}
            values.update(search_values)
            values.update({"product_status": "active", "version": 1, "source_form": "create",
                           "source_data_id": batch["source_data_id"], "last_deliver_id": deliver_id,
                           "created_by": operator, "updated_by": operator})
            result = connection.execute(text(
                "INSERT INTO product_archive (" + ",".join(f"`{c}`" for c in columns) + ") VALUES (" +
                ",".join(f":{c}" for c in columns) + ")"
            ), values)
            product_id = result.lastrowid
            affected.append(row["product_no"])
            after = fetch_product_by_id(connection, product_id)
            insert_change_log(connection, deliver_id, product_id, "create", None, after, None, operator)
            output.append(after)
            continue
        before = current_by_id[row["product_id"]]
        affected.append(before["product_no"])
        if action == "delete":
            insert_change_log(connection, deliver_id, before["product_id"], "delete", before, None,
                              batch["operation_reason"], operator)
            result = connection.execute(text(
                "DELETE FROM product_archive WHERE product_id=:product_id AND version=:version"
            ), {"product_id": before["product_id"], "version": row["version"]})
            if result.rowcount != 1:
                raise InfrastructureError("商品版本在事务中发生变化")
            continue
        fields = DAILY_FIELDS if action == "update" else LOW_FREQUENCY_FIELDS if action == "low_frequency" else ()
        params = {field: row.get(field) for field in fields}
        if action == "status":
            params["product_status"] = "inactive" if batch["operation"] == "deactivate" else "active"
            fields = ("product_status",)
        params.update({"product_id": row["product_id"], "version": row["version"],
                       "source_form": action, "source_data_id": batch["source_data_id"],
                       "deliver_id": deliver_id, "operator": operator})
        assignments = [f"`{field}`=:{field}" for field in fields]
        assignments += ["version=version+1", "source_form=:source_form", "source_data_id=:source_data_id",
                        "last_deliver_id=:deliver_id", "updated_by=:operator", "updated_at=CURRENT_TIMESTAMP(6)"]
        result = connection.execute(text(
            "UPDATE product_archive SET " + ",".join(assignments) +
            " WHERE product_id=:product_id AND version=:version"
        ), params)
        if result.rowcount != 1:
            raise InfrastructureError("商品版本在事务中发生变化")
        after = fetch_product_by_id(connection, row["product_id"])
        insert_change_log(connection, deliver_id, row["product_id"], action, before, after,
                          batch["operation_reason"] or None, operator)
        output.append(after)
    recalculate_duplicate_flags(connection, affected, deliver_id, operator)
    # Refresh output after duplicate flags have been recalculated.
    return [fetch_product_by_id(connection, item["product_id"]) for item in output]


def process_batch_event(batch, deliver_id, operator, payload):
    engine = delete_engine if batch["action"] == "delete" else write_engine
    try:
        with engine.begin() as connection:
            existing = claim_event(connection, deliver_id, batch, payload)
            if existing:
                return existing
            current_rows = fetch_products_for_update(connection, batch)
            errors = validate_database_state(batch, current_rows)
            if errors:
                result = {"success": False, "duplicate": False, "callback_completed": False,
                          "count": 0, "errors": errors, "data": []}
                finish_event(connection, deliver_id, result)
                return result
            data = execute_mutations(connection, batch, deliver_id, operator, current_rows)
            result = {"success": True, "duplicate": False, "callback_completed": False,
                      "count": len(batch["rows"]), "errors": [], "data": json_safe(data)}
            finish_event(connection, deliver_id, result)
    except IntegrityError as exc:
        raise InfrastructureError("并发写入冲突，请由简道云重试") from exc
    return result


def mark_callback_completed(form_name, deliver_id):
    engine = delete_engine if form_name == "delete" else write_engine
    with engine.begin() as connection:
        connection.execute(text(
            "UPDATE product_sync_events SET callback_completed_at=CURRENT_TIMESTAMP(6) "
            "WHERE deliver_id=:deliver_id AND callback_completed_at IS NULL"
        ), {"deliver_id": deliver_id})


def result_field_mapping(form_name):
    env_name = f"{FORM_PREFIX[form_name]}_RESULT_FIELD_MAP"
    mapping, source_name = configured_mapping(form_name, "result", env_name)
    required = {"sync_status", "success_count", "error_detail", "synced_at", "deliver_id"}
    if not isinstance(mapping, dict) or not required.issubset(mapping):
        raise ConfigurationError(f"{source_name}缺少结果字段映射")
    widget_ids = [mapping[key] for key in sorted(required)]
    if any(not isinstance(widget_id, str) or not widget_id.strip() for widget_id in widget_ids):
        raise ConfigurationError(f"{source_name}中的字段ID必须是非空字符串")
    if len(widget_ids) != len(set(widget_ids)):
        raise ConfigurationError(f"{source_name}中的字段ID不能重复")
    return mapping


def format_error_detail(total_count, errors):
    if not errors:
        return ""
    shown = errors[:20]
    suffix = [f"另有{len(errors)-20}条错误"] if len(errors) > 20 else []
    return "\n".join([f"本批次共{total_count}行，整批未写入：", *shown, *suffix])


def update_jdy_sync_result(form_name, data_id, result, deliver_id, total_count):
    prefix = FORM_PREFIX[form_name]
    api_key, app_id = os.getenv("JDY_API_KEY", ""), os.getenv("JDY_APP_ID", "")
    entry_id = os.getenv(f"{prefix}_ENTRY_ID", "")
    if not all((api_key, app_id, entry_id, data_id)):
        raise ConfigurationError("简道云API回写配置不完整")
    fields = result_field_mapping(form_name)
    values = {
        "sync_status": "同步成功" if result["success"] else "同步失败",
        "success_count": result["count"],
        "error_detail": format_error_detail(total_count, result["errors"]),
        "synced_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "deliver_id": deliver_id,
    }
    try:
        response = requests.post(
            "https://api.jiandaoyun.com/api/v5/app/entry/data/update",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={"app_id": app_id, "entry_id": entry_id, "data_id": data_id,
                  "data": {fields[key]: {"value": value} for key, value in values.items()},
                  "is_start_trigger": False},
            timeout=(1.0, float(os.getenv("JDY_API_READ_TIMEOUT", "1.5"))),
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        raise InfrastructureError("简道云同步结果回写失败") from exc


def handle_batch_webhook(form_name):
    started_at = time.monotonic()
    prefix = FORM_PREFIX[form_name]
    body, deliver_id, error = verify_jdy_webhook(f"{prefix}_SECRET")
    if error:
        return error
    if body.get("op") != "data_create":
        return json_response(True, "已忽略非新增数据事件", ignored=True, deliver_id=deliver_id)
    data = body.get("data")
    try:
        mapping = load_form_mapping(form_name)
        batch = parse_batch_payload(data, form_name, mapping)
        result = process_batch_event(batch, deliver_id, get_operator(data), body)
        if not (result["duplicate"] and result["callback_completed"]):
            update_jdy_sync_result(form_name, batch["source_data_id"], result, deliver_id, len(batch["rows"]))
            mark_callback_completed(form_name, deliver_id)
    except BatchBusinessError as exc:
        source_data_id = ""
        if isinstance(data, dict):
            source_data_id = str(unwrap(data.get("_id") or data.get("data_id") or ""))[:128]
        if source_data_id:
            failure = {"success": False, "count": 0, "errors": exc.errors}
            total_count = 0
            if isinstance(data, dict):
                raw_items = unwrap(data.get(mapping["subform"]))
                total_count = len(raw_items) if isinstance(raw_items, list) else 0
            try:
                update_jdy_sync_result(form_name, source_data_id, failure, deliver_id, total_count)
            except (ConfigurationError, InfrastructureError):
                logger.exception("Failed to write validation result: %s", deliver_id)
                return json_response(False, "同步结果回写失败", 503, deliver_id=deliver_id)
        return json_response(True, "批次校验失败", business_success=False,
                             errors=exc.errors, deliver_id=deliver_id)
    except (ConfigurationError, InfrastructureError, SQLAlchemyError):
        logger.exception("Batch synchronization failed: %s", deliver_id)
        return json_response(False, "商品同步服务暂时不可用", 503, deliver_id=deliver_id)
    elapsed_ms = int((time.monotonic() - started_at) * 1000)
    if elapsed_ms >= int(os.getenv("SYNC_WARN_MS", "1500")):
        logger.warning("Slow synchronous webhook: form=%s deliver_id=%s elapsed_ms=%s",
                       form_name, deliver_id, elapsed_ms)
    return json_response(True, "商品同步成功" if result["success"] else "批次校验失败",
                         business_success=result["success"], duplicate=result["duplicate"],
                         success_count=result["count"], errors=result["errors"], deliver_id=deliver_id,
                         elapsed_ms=elapsed_ms)


@app.after_request
def add_headers(response):
    response.headers.update({"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
                             "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if request.path.startswith("/v1/products/"):
        allowed_origin = os.getenv("CORS_ALLOW_ORIGIN", "").strip()
        if allowed_origin:
            response.headers["Access-Control-Allow-Origin"] = allowed_origin
        response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
        response.headers["Access-Control-Allow-Methods"] = "POST, OPTIONS"
    return response


@app.get("/health")
def health():
    auth = check_read_token()
    if auth:
        return auth
    try:
        with read_engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        return json_response(False, "数据库暂时不可用", 503, database="unavailable")
    return json_response(True, database="connected")


def lookup_response(include_inactive):
    if request.method == "OPTIONS":
        return "", 204
    auth = check_read_token()
    if auth:
        return auth
    payload = request.get_json(silent=True) or {}
    try:
        product_no, lookup_product_no = normalize_lookup_product_no(payload.get("product_no"))
        brand = normalize_text(payload.get("brand"), "品牌", 64, False)
        operation = normalize_text(payload.get("operation"), "操作类型", 32, False)
        expected_status = None
        if operation:
            if not include_inactive:
                raise ValueError("销售查询不支持操作类型参数")
            normalized_operation = STATUS_OPERATIONS.get(operation)
            if not normalized_operation:
                raise ValueError("操作类型必须是停用商品或启用商品")
            operation = "停用商品" if normalized_operation == "deactivate" else "启用商品"
            expected_status = "active" if normalized_operation == "deactivate" else "inactive"
        rows = lookup_rows(lookup_product_no, brand, include_inactive, expected_status)
        approximate_rows = []
        if not include_inactive and not brand and not rows:
            approximate_rows = approximate_lookup_rows(lookup_product_no)
    except ValueError as exc:
        error_message = str(exc)
        if error_message.startswith("Product No只能包含"):
            query_hint = "Product No格式错误，只能使用数字、大写字母、-、空格、*、()或."
        elif error_message.startswith("操作类型") or error_message.startswith("销售查询"):
            query_hint = error_message
        else:
            query_hint = error_message
        # JianDaoYun applies response mappings only to successful HTTP responses.
        # Treat invalid interactive lookup input as a displayable business result;
        # signed batch write endpoints continue to reject invalid Product No values.
        return json_response(False, error_message, 200, found=False, match_count=0,
                             query_validation=1,
                             data={field: None for field in (PRODUCT_COLUMNS if include_inactive else SALES_FIELDS)},
                             query_hint=query_hint,
                             approximate_candidate_count=0, approximate_candidates=[],
                             approximate_candidates_text="")
    except SQLAlchemyError:
        return json_response(False, "商品查询服务暂时不可用", 503, found=False,
                             match_count=0, query_validation=1, data={})
    if approximate_rows:
        result = approximate_lookup_payload(approximate_rows, product_no)
    else:
        result = lookup_payload(rows, product_no, include_inactive, brand, operation)
    return json_response(True, "未找到该商品" if not result["found"] else "", **result)


def batch_lookup_response():
    if request.method == "OPTIONS":
        return "", 204
    auth = check_read_token()
    if auth:
        return auth
    payload = request.get_json(silent=True)
    try:
        request_rows = normalize_batch_lookup_rows(parse_batch_lookup_request(payload))
        product_nos = [
            row["product_no"] for row in request_rows
            if row["product_no"] is not None and row["input_error"] is None
        ]
        database_rows = batch_lookup_rows(product_nos)
    except ValueError as exc:
        return json_response(False, str(exc), 400, row_count=0, rows=[])
    except SQLAlchemyError:
        return json_response(False, "商品批量查询服务暂时不可用", 503,
                             row_count=0, rows=[])
    result_rows = batch_lookup_result_rows(request_rows, database_rows)
    pending_count = sum(row["query_validation"] for row in result_rows)
    message = "" if pending_count == 0 else f"{pending_count}行未锁定商品"
    return json_response(True, message, row_count=len(result_rows),
                         pending_count=pending_count, rows=result_rows)


def create_check_response():
    if request.method == "OPTIONS":
        return "", 204
    auth = check_read_token()
    if auth:
        return auth
    payload = request.get_json(silent=True) or {}
    try:
        product_no = normalize_product_no(payload.get("product_no"))
        brand = normalize_text(payload.get("brand"), "品牌", 64, True)
        rows = business_key_lookup_rows(product_no, brand)
    except ValueError as exc:
        error_message = str(exc)
        if error_message.startswith("Product No只能包含"):
            query_hint = "Product No格式错误，只能使用数字、大写字母、-、空格、*、()或."
        elif error_message == "Product No不能为空" or error_message == "品牌不能为空":
            query_hint = "请填写Product No并选择品牌后查重"
        else:
            query_hint = error_message
        return json_response(False, error_message, 200, found=False, exists=False,
                             match_count=-1, create_validation=1,
                             checked_product_no="", checked_brand="", data={},
                             query_hint=query_hint)
    except SQLAlchemyError:
        return json_response(False, "商品查重服务暂时不可用", 503, found=False,
                             exists=False, match_count=-1, create_validation=1,
                             checked_product_no="", checked_brand="", data={})
    count = len(rows)
    exists = count > 0
    query_hint = ("该Product No与品牌组合已存在，不允许重复新增"
                  if exists else "该Product No与品牌组合不存在，可以新增")
    return json_response(True, "", found=exists, exists=exists, match_count=count,
                         create_validation=1 if exists else 0,
                         checked_product_no=product_no, checked_brand=brand,
                         data={}, query_hint=query_hint)


@app.route("/v1/products/lookup", methods=["POST", "OPTIONS"])
def lookup_product():
    return lookup_response(False)


@app.route("/v1/products/batch-lookup", methods=["POST", "OPTIONS"])
def batch_lookup_product():
    return batch_lookup_response()


@app.route("/v1/products/maintenance-lookup", methods=["POST", "OPTIONS"])
def maintenance_lookup_product():
    return lookup_response(True)


@app.route("/v1/products/create-check", methods=["POST", "OPTIONS"])
def create_check_product():
    return create_check_response()


@app.post("/v1/webhooks/jdy/products/batch-create")
def create_products():
    return handle_batch_webhook("create")


@app.post("/v1/webhooks/jdy/products/batch-update")
def update_products():
    return handle_batch_webhook("update")


@app.post("/v1/webhooks/jdy/products/batch-status")
def status_products():
    return handle_batch_webhook("status")


@app.post("/v1/webhooks/jdy/products/batch-low-frequency")
def low_frequency_products():
    return handle_batch_webhook("low_frequency")


@app.post("/v1/webhooks/jdy/products/batch-delete")
def delete_products():
    return handle_batch_webhook("delete")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=9000)
