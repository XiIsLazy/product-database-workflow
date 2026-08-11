import hashlib
import hmac
import json
import logging
import os
import re
import time
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation

import requests
from flask import Flask, jsonify, request
from sqlalchemy import URL, bindparam, create_engine, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

try:
    import redis
    from redis.exceptions import RedisError
except ImportError:  # pragma: no cover - deployment dependency check
    redis = None

    class RedisError(Exception):
        pass


app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = int(os.getenv("MAX_REQUEST_BYTES", "1048576"))
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger(__name__)

MAX_BATCH_ROWS = int(os.getenv("MAX_BATCH_ROWS", "200"))
PRODUCT_NO_PATTERN = re.compile(r"^[0-9A-Z._/-]{1,64}$")
STATUS_OPERATIONS = {
    "停用商品": "deactivate",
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
_redis_client = None
_redis_initialized = False


def redis_enabled():
    return os.getenv("REDIS_ENABLED", "false").lower() in {"1", "true", "yes"}


def get_redis_client():
    global _redis_client, _redis_initialized
    if not redis_enabled() or redis is None:
        return None
    if _redis_initialized:
        return _redis_client
    _redis_initialized = True
    try:
        _redis_client = redis.Redis(
            host=os.environ["REDIS_HOST"], port=int(os.getenv("REDIS_PORT", "6379")),
            db=int(os.getenv("REDIS_DB", "0")),
            username=os.getenv("REDIS_USERNAME") or None,
            password=os.getenv("REDIS_PASSWORD") or None,
            ssl=os.getenv("REDIS_SSL", "false").lower() in {"1", "true", "yes"},
            socket_connect_timeout=float(os.getenv("REDIS_CONNECT_TIMEOUT_SECONDS", "0.3")),
            socket_timeout=float(os.getenv("REDIS_READ_TIMEOUT_SECONDS", "0.5")),
            decode_responses=True,
        )
    except (KeyError, ValueError, RedisError):
        logger.warning("Redis initialization failed; using MySQL only")
        _redis_client = None
    return _redis_client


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
        raise ValueError("Product No只能包含大写字母、数字及-._/，长度1～64")
    return product_no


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
        try:
            return date.fromisoformat(value.strip())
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
        main = {"delete_reason": "delete_reason", "confirm_text": "confirm_text", "risk_confirm": "risk_confirm"}
    return {"subform": "items", "main": main, "row": row}


def load_form_mapping(form_name):
    env_name = f"{FORM_PREFIX[form_name]}_FORM_MAP"
    raw = os.getenv(env_name, "").strip()
    if not raw:
        return default_mapping(form_name)
    try:
        mapping = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ConfigurationError(f"{env_name}不是有效JSON") from exc
    if not isinstance(mapping, dict) or not isinstance(mapping.get("subform"), str):
        raise ConfigurationError(f"{env_name}结构无效")
    if not isinstance(mapping.get("main"), dict) or not isinstance(mapping.get("row"), dict):
        raise ConfigurationError(f"{env_name}结构无效")
    expected = default_mapping(form_name)
    missing_main = set(expected["main"]) - set(mapping["main"])
    missing_row = set(expected["row"]) - set(mapping["row"])
    if missing_main or missing_row:
        raise ConfigurationError(
            f"{env_name}缺少字段：" + ", ".join(sorted(missing_main | missing_row))
        )
    widget_ids = [mapping["subform"], *mapping["main"].values(), *mapping["row"].values()]
    if any(not isinstance(widget_id, str) or not widget_id.strip() for widget_id in widget_ids):
        raise ConfigurationError(f"{env_name}中的字段ID必须是非空字符串")
    if len(widget_ids) != len(set(widget_ids)):
        raise ConfigurationError(f"{env_name}中的字段ID不能重复")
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
                raise BatchBusinessError(["操作类型必须是停用商品或恢复启用商品"])
            reason = normalize_text(mapped_value(data, main, "operation_reason"), "操作原因", 1000, True)
        elif form_name == "delete":
            reason = normalize_text(mapped_value(data, main, "delete_reason"), "永久删除原因", 1000, True)
            confirm = normalize_text(mapped_value(data, main, "confirm_text"), "确认文字", 32, True)
            if confirm != "确认永久删除":
                raise BatchBusinessError(["确认文字必须为“确认永久删除”"])
            if not normalize_bool(mapped_value(data, main, "risk_confirm"), "风险确认"):
                raise BatchBusinessError(["必须勾选永久删除风险确认"])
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


def product_select_statement(include_inactive, for_update=False, by_ids=False):
    columns = ", ".join(f"`{column}`" for column in PRODUCT_COLUMNS)
    where = "product_id IN :values" if by_ids else "product_no = :product_no"
    status = "" if include_inactive else " AND product_status = 'active'"
    lock = " FOR UPDATE" if for_update else ""
    sql = f"SELECT {columns} FROM product_archive WHERE {where}{status} ORDER BY product_no, brand, product_id{lock}"
    statement = text(sql)
    return statement.bindparams(bindparam("values", expanding=True)) if by_ids else statement


def fetch_lookup_rows(connection, product_no, brand=None, include_inactive=False):
    rows = connection.execute(
        product_select_statement(include_inactive), {"product_no": product_no}
    ).mappings().all()
    result = [dict(row) for row in rows]
    if brand:
        result = [row for row in result if row["brand"] == brand]
    return result


def cache_key(scope, product_no, brand):
    no_hash = hashlib.sha256(product_no.encode()).hexdigest()
    brand_hash = hashlib.sha256((brand or "*").encode()).hexdigest()
    return f"product:lookup:v1:{scope}:{no_hash}:{brand_hash}", f"product:lookup-keys:v1:{no_hash}"


def cache_get(scope, product_no, brand):
    client = get_redis_client()
    if client is None:
        return None
    key, _ = cache_key(scope, product_no, brand)
    try:
        value = client.get(key)
        return json.loads(value) if value else None
    except (RedisError, json.JSONDecodeError):
        logger.warning("Redis read failed; using MySQL")
        return None


def cache_set(scope, product_no, brand, rows):
    client = get_redis_client()
    if client is None:
        return
    key, set_key = cache_key(scope, product_no, brand)
    ttl = int(os.getenv("REDIS_LOOKUP_TTL_SECONDS", "300"))
    try:
        pipe = client.pipeline()
        pipe.setex(key, ttl, dump_json(rows))
        pipe.sadd(set_key, key)
        pipe.expire(set_key, ttl + 60)
        pipe.execute()
    except RedisError:
        logger.warning("Redis write failed; continuing without cache")


def invalidate_product_cache(product_nos):
    client = get_redis_client()
    if client is None:
        return
    try:
        for product_no in set(product_nos):
            _, set_key = cache_key("sales", product_no, None)
            keys = list(client.smembers(set_key))
            if keys:
                client.delete(*keys)
            client.delete(set_key)
    except RedisError:
        logger.warning("Redis invalidation failed; cached values will expire")


def lookup_rows(product_no, brand, include_inactive):
    scope = "maintenance" if include_inactive else "sales"
    cached = cache_get(scope, product_no, brand)
    if cached is not None:
        return cached
    with read_engine.connect() as connection:
        rows = fetch_lookup_rows(connection, product_no, brand, include_inactive)
    safe_rows = json_safe(rows)
    cache_set(scope, product_no, brand, safe_rows)
    return safe_rows


def lookup_payload(rows, product_no, include_inactive):
    count = len(rows)
    candidates = [
        {"brand": row["brand"], "product_name_zh": row["product_name_zh"],
         "product_status": row["product_status"]}
        for row in rows
    ] if count > 1 else []
    data = {}
    if count == 1:
        fields = PRODUCT_COLUMNS if include_inactive else SALES_FIELDS
        data = {field: rows[0].get(field) for field in fields}
    return {"found": count > 0, "match_count": count, "requires_brand": count > 1,
            "candidates": candidates, "data": data, "product_no": product_no}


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
            columns = ["product_no", *DAILY_FIELDS, "product_status", "version", "source_form",
                       "source_data_id", "last_deliver_id", "created_by", "updated_by"]
            values = {field: row.get(field) for field in ["product_no", *DAILY_FIELDS]}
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
    invalidate_product_cache(row["product_no"] for row in batch["rows"])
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
    try:
        mapping = json.loads(os.getenv(env_name, ""))
    except json.JSONDecodeError as exc:
        raise ConfigurationError(f"{env_name}不是有效JSON") from exc
    required = {"sync_status", "success_count", "error_detail", "synced_at", "deliver_id"}
    if not isinstance(mapping, dict) or not required.issubset(mapping):
        raise ConfigurationError(f"{env_name}缺少结果字段映射")
    widget_ids = [mapping[key] for key in sorted(required)]
    if any(not isinstance(widget_id, str) or not widget_id.strip() for widget_id in widget_ids):
        raise ConfigurationError(f"{env_name}中的字段ID必须是非空字符串")
    if len(widget_ids) != len(set(widget_ids)):
        raise ConfigurationError(f"{env_name}中的字段ID不能重复")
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
    redis_status = "disabled"
    client = get_redis_client()
    if client is not None:
        try:
            client.ping()
            redis_status = "connected"
        except RedisError:
            redis_status = "unavailable"
    return json_response(True, database="connected", redis=redis_status)


def lookup_response(include_inactive):
    if request.method == "OPTIONS":
        return "", 204
    auth = check_read_token()
    if auth:
        return auth
    payload = request.get_json(silent=True) or {}
    try:
        product_no = normalize_product_no(payload.get("product_no"))
        brand = normalize_text(payload.get("brand"), "品牌", 64, False)
        rows = lookup_rows(product_no, brand, include_inactive)
    except ValueError as exc:
        return json_response(False, str(exc), 400, found=False, match_count=0, data={})
    except SQLAlchemyError:
        return json_response(False, "商品查询服务暂时不可用", 503, found=False, match_count=0, data={})
    result = lookup_payload(rows, product_no, include_inactive)
    return json_response(True, "未找到该商品" if not result["found"] else "", **result)


@app.route("/v1/products/lookup", methods=["POST", "OPTIONS"])
def lookup_product():
    return lookup_response(False)


@app.route("/v1/products/maintenance-lookup", methods=["POST", "OPTIONS"])
def maintenance_lookup_product():
    return lookup_response(True)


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
