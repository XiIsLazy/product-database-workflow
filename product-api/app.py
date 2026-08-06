import hashlib
import hmac
import json
import logging
import os
import time
from datetime import date, datetime, timezone
from decimal import Decimal

import requests
from flask import Flask, jsonify, request
from sqlalchemy import URL, bindparam, create_engine, text
from sqlalchemy.exc import SQLAlchemyError


app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = int(
    os.getenv("MAX_REQUEST_BYTES", str(512 * 1024))
)
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger(__name__)

MAX_BATCH_ROWS = 200
PRODUCT_NO_MAX_LENGTH = 64
PRODUCT_NAME_MAX_LENGTH = 255
REASON_MAX_LENGTH = 512

OPERATION_ALIASES = {
    "deactivate": "deactivate",
    "停用商品": "deactivate",
    "停用": "deactivate",
    "reactivate": "reactivate",
    "启用商品": "reactivate",
    "启用": "reactivate",
    "恢复启用商品": "reactivate",
    "恢复启用": "reactivate",
}

DEFAULT_FORM_MAPPINGS = {
    "create": {
        "subform": "items",
        "main": {},
        "row": {
            "product_no": "product_no",
            "product_name": "product_name",
        },
    },
    "rename": {
        "subform": "items",
        "main": {},
        "row": {
            "product_no": "product_no",
            "current_product_name": "current_product_name",
            "new_product_name": "new_product_name",
            "original_updated_at": "original_updated_at",
            "original_version": "original_version",
        },
    },
    "status": {
        "subform": "items",
        "main": {
            "operation": "operation",
            "operation_reason": "operation_reason",
        },
        "row": {
            "product_no": "product_no",
            "product_name": "product_name",
            "original_updated_at": "original_updated_at",
            "original_version": "original_version",
        },
    },
}


class BatchBusinessError(Exception):
    def __init__(self, errors):
        super().__init__("; ".join(errors))
        self.errors = errors


class ConfigurationError(Exception):
    pass


class InfrastructureError(Exception):
    pass


def build_engine(username, password):
    database_url = URL.create(
        drivername="mysql+pymysql",
        username=username,
        password=password,
        host=os.environ["DB_HOST"],
        port=int(os.getenv("DB_PORT", "3306")),
        database=os.environ["DB_NAME"],
    )
    return create_engine(
        database_url,
        pool_pre_ping=True,
        pool_recycle=300,
        pool_size=2,
        max_overflow=3,
        pool_timeout=2,
        connect_args={
            "connect_timeout": 3,
            "read_timeout": 3,
            "write_timeout": 3,
            "charset": "utf8mb4",
        },
    )


default_db_user = os.environ["DB_USER"]
default_db_password = os.environ["DB_PASSWORD"]
read_db_user = os.getenv("READ_DB_USER", default_db_user)
read_db_password = os.getenv(
    "READ_DB_PASSWORD", default_db_password
)
write_db_user = os.getenv("WRITE_DB_USER", default_db_user)
write_db_password = os.getenv(
    "WRITE_DB_PASSWORD", default_db_password
)

read_engine = build_engine(read_db_user, read_db_password)
if (
    read_db_user == write_db_user
    and read_db_password == write_db_password
):
    write_engine = read_engine
else:
    write_engine = build_engine(
        write_db_user, write_db_password
    )


def json_response(success, message="", status_code=200, **extra):
    return jsonify(
        {"success": success, "message": message, **extra}
    ), status_code


def json_safe(value):
    if isinstance(value, dict):
        return {
            key: json_safe(item) for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value


def dump_json(value):
    return json.dumps(
        json_safe(value),
        ensure_ascii=False,
        separators=(",", ":"),
    )


def normalize_text(value, field_label, max_length, required):
    if value is None:
        result = ""
    elif isinstance(value, str):
        result = value.strip()
    else:
        raise ValueError(f"{field_label}必须是文本")
    if required and not result:
        raise ValueError(f"{field_label}不能为空")
    if len(result) > max_length:
        raise ValueError(
            f"{field_label}长度不能超过{max_length}个字符"
        )
    return result


def check_read_token():
    expected = os.getenv("READ_API_TOKEN", "")
    if not expected:
        logger.error("READ_API_TOKEN is not configured")
        return json_response(
            False, "查询接口尚未配置认证信息", 503
        )
    authorization = request.headers.get("Authorization", "")
    scheme, separator, supplied = authorization.partition(" ")
    if (
        not separator
        or scheme.lower() != "bearer"
        or not hmac.compare_digest(supplied, expected)
    ):
        return json_response(False, "未授权访问", 401)
    return None


def make_signature(nonce, payload, secret, timestamp):
    content = ":".join(
        [nonce, payload, secret, timestamp]
    ).encode("utf-8")
    return hashlib.sha1(content).hexdigest()


def verify_jdy_webhook(secret_environment_name):
    secret = os.getenv(secret_environment_name, "")
    if not secret:
        logger.error("%s is not configured", secret_environment_name)
        return None, None, json_response(
            False, "Webhook认证信息尚未配置", 503
        )

    nonce = request.args.get("nonce", "")
    timestamp = request.args.get("timestamp", "")
    signature = request.headers.get("X-JDY-Signature", "")
    deliver_id = request.headers.get("X-JDY-DeliverId", "")
    if not all([nonce, timestamp, signature, deliver_id]):
        return None, None, json_response(
            False, "Webhook认证参数不完整", 401
        )
    if len(deliver_id) > 128:
        return None, None, json_response(
            False, "投递ID格式无效", 400
        )

    try:
        timestamp_value = int(timestamp)
        max_skew = int(
            os.getenv("JDY_MAX_CLOCK_SKEW_SECONDS", "900")
        )
    except ValueError:
        return None, None, json_response(
            False, "Webhook时间戳格式无效", 401
        )
    if abs(int(time.time()) - timestamp_value) > max_skew:
        return None, None, json_response(
            False, "Webhook请求已过期", 401
        )

    payload = request.get_data(cache=True, as_text=True)
    expected = make_signature(
        nonce, payload, secret, timestamp
    )
    supplied = signature.removeprefix("sha1=")
    if not hmac.compare_digest(supplied, expected):
        return None, None, json_response(
            False, "Webhook签名验证失败", 401
        )
    try:
        body = json.loads(payload)
    except json.JSONDecodeError:
        return None, None, json_response(
            False, "请求体不是有效的JSON", 400
        )
    if not isinstance(body, dict):
        return None, None, json_response(
            False, "请求体必须是JSON对象", 400
        )
    return body, deliver_id, None


def unwrap_widget_value(value):
    if isinstance(value, dict) and "value" in value:
        return value["value"]
    return value


def load_form_mapping(environment_name, form_name):
    default = DEFAULT_FORM_MAPPINGS[form_name]
    raw = os.getenv(environment_name, "").strip()
    if not raw:
        return json.loads(json.dumps(default))
    try:
        mapping = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ConfigurationError(
            f"{environment_name}不是有效的JSON"
        ) from exc
    if not isinstance(mapping, dict):
        raise ConfigurationError(
            f"{environment_name}必须是JSON对象"
        )
    if not isinstance(mapping.get("subform"), str):
        raise ConfigurationError(
            f"{environment_name}.subform必须是字段ID"
        )
    for section in ("main", "row"):
        if not isinstance(mapping.get(section), dict):
            raise ConfigurationError(
                f"{environment_name}.{section}必须是JSON对象"
            )
        if not all(
            isinstance(value, str) and value
            for value in mapping[section].values()
        ):
            raise ConfigurationError(
                f"{environment_name}.{section}字段ID无效"
            )
    return mapping


def mapped_value(container, mapping, logical_name):
    widget_id = mapping.get(logical_name)
    if widget_id and widget_id in container:
        return unwrap_widget_value(container[widget_id])
    if logical_name in container:
        return unwrap_widget_value(container[logical_name])
    return None


def normalize_version(value):
    if value in (None, ""):
        raise ValueError("原版本号不能为空")
    try:
        version = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("原版本号必须是正整数") from exc
    if version < 1:
        raise ValueError("原版本号必须是正整数")
    return version


def validate_batch_rows(action, operation, rows):
    errors = []
    if not rows:
        return ["子表单至少需要一行商品"]
    if len(rows) > MAX_BATCH_ROWS:
        return [f"子表单最多允许{MAX_BATCH_ROWS}行"]

    seen = {}
    for row in rows:
        row_no = row["row_no"]
        prefix = f"第{row_no}行"
        try:
            product_no = normalize_text(
                row.get("product_no"),
                "Product No",
                PRODUCT_NO_MAX_LENGTH,
                True,
            )
            row["product_no"] = product_no
            if product_no in seen:
                errors.append(
                    f"{prefix}：Product No与第"
                    f"{seen[product_no]}行重复"
                )
            else:
                seen[product_no] = row_no

            if action == "create":
                row["product_name"] = normalize_text(
                    row.get("product_name"),
                    "Product Name",
                    PRODUCT_NAME_MAX_LENGTH,
                    True,
                )
            elif action in ("rename", "status"):
                row["original_version"] = normalize_version(
                    row.get("original_version")
                )
                if action == "rename":
                    row["new_product_name"] = normalize_text(
                        row.get("new_product_name"),
                        "修改后Product Name",
                        PRODUCT_NAME_MAX_LENGTH,
                        True,
                    )
        except ValueError as exc:
            errors.append(f"{prefix}：{exc}")
    return errors


def parse_batch_payload(data, action, mapping):
    if not isinstance(data, dict):
        raise BatchBusinessError(["Webhook缺少data对象"])
    source_data_id = unwrap_widget_value(
        data.get("_id") or data.get("data_id") or ""
    )
    source_data_id = str(source_data_id or "")[:64]

    operation = action
    operation_reason = ""
    if action == "status":
        raw_operation = mapped_value(
            data, mapping["main"], "operation"
        )
        operation = OPERATION_ALIASES.get(
            str(raw_operation or "").strip()
        )
        if operation is None:
            raise BatchBusinessError(
                ["操作类型必须是停用商品或恢复启用商品"]
            )
        try:
            operation_reason = normalize_text(
                mapped_value(
                    data,
                    mapping["main"],
                    "operation_reason",
                ),
                "操作原因",
                REASON_MAX_LENGTH,
                True,
            )
        except ValueError as exc:
            raise BatchBusinessError([str(exc)]) from exc

    raw_rows = mapped_value(
        data, {"items": mapping["subform"]}, "items"
    )
    if raw_rows is None:
        raw_rows = []
    if not isinstance(raw_rows, list):
        raise BatchBusinessError(["子表单数据格式无效"])

    rows = []
    for index, raw_row in enumerate(raw_rows, start=1):
        if not isinstance(raw_row, dict):
            rows.append({"row_no": index})
            continue
        row = {
            "row_no": index,
            "row_id": str(
                unwrap_widget_value(raw_row.get("_id") or "")
                or ""
            )[:64],
        }
        for logical_name in mapping["row"]:
            row[logical_name] = mapped_value(
                raw_row, mapping["row"], logical_name
            )
        rows.append(row)

    errors = validate_batch_rows(action, operation, rows)
    if errors:
        raise BatchBusinessError(errors)
    return {
        "source_data_id": source_data_id,
        "action": action,
        "operation": operation,
        "operation_reason": operation_reason,
        "rows": rows,
    }


def get_operator(data):
    operator = (
        data.get("creator")
        or data.get("updater")
        or data.get("submitter")
        or {}
    )
    if isinstance(operator, dict):
        value = (
            operator.get("username")
            or operator.get("name")
            or operator.get("_id")
            or ""
        )
    else:
        value = str(operator)
    return value[:128]


def product_select_sql(include_inactive, for_update):
    status_clause = (
        "" if include_inactive
        else " AND product_status = 'active'"
    )
    lock_clause = " FOR UPDATE" if for_update else ""
    return text(f"""
        SELECT
            product_id,
            product_no,
            product_name,
            product_status,
            version,
            created_at,
            updated_at
        FROM products
        WHERE product_no = :product_no
        {status_clause}
        LIMIT 1{lock_clause}
    """)


def fetch_product(
    connection,
    product_no,
    include_inactive,
    for_update=False,
):
    row = connection.execute(
        product_select_sql(include_inactive, for_update),
        {"product_no": product_no},
    ).mappings().first()
    return dict(row) if row is not None else None


def fetch_products_batch(connection, product_nos, for_update):
    lock_clause = " FOR UPDATE" if for_update else ""
    statement = text(f"""
        SELECT
            product_id,
            product_no,
            product_name,
            product_status,
            version,
            created_at,
            updated_at
        FROM products
        WHERE product_no IN :product_nos
        ORDER BY product_no
        {lock_clause}
    """).bindparams(bindparam("product_nos", expanding=True))
    rows = connection.execute(
        statement, {"product_nos": sorted(product_nos)}
    ).mappings().all()
    return {row["product_no"]: dict(row) for row in rows}


def fetch_products_for_update(connection, product_nos):
    return fetch_products_batch(
        connection, product_nos, for_update=True
    )


def validate_database_state(batch, current_products):
    errors = []
    action = batch["action"]
    operation = batch["operation"]
    for row in batch["rows"]:
        prefix = f"第{row['row_no']}行"
        current = current_products.get(row["product_no"])
        if action == "create":
            if current is not None:
                suffix = (
                    "且已停用"
                    if current["product_status"] == "inactive"
                    else ""
                )
                errors.append(
                    f"{prefix}：Product No已存在{suffix}"
                )
            continue
        if current is None:
            errors.append(f"{prefix}：Product No不存在")
            continue
        if current["version"] != row["original_version"]:
            errors.append(
                f"{prefix}：商品已被其他人修改，请重新查询"
            )
            continue
        if action == "rename":
            if current["product_name"] == row["new_product_name"]:
                errors.append(
                    f"{prefix}：修改后名称与当前名称相同"
                )
        elif (
            action == "status"
            and operation == "reactivate"
            and current["product_status"] != "inactive"
        ):
            errors.append(f"{prefix}：商品当前不是停用状态")
        elif (
            action == "status"
            and operation == "deactivate"
            and current["product_status"] != "active"
        ):
            errors.append(f"{prefix}：商品已经停用")
    return errors


def insert_product_rows(
    connection, rows, source_data_id, deliver_id, operator
):
    statement = text("""
        INSERT INTO products (
            product_no,
            product_name,
            product_status,
            version,
            source_form,
            source_data_id,
            last_deliver_id,
            updated_by
        ) VALUES (
            :product_no,
            :product_name,
            'active',
            1,
            'create_form',
            :source_data_id,
            :deliver_id,
            :operator
        )
    """)
    connection.execute(
        statement,
        [
            {
                "product_no": row["product_no"],
                "product_name": row["product_name"],
                "source_data_id": source_data_id,
                "deliver_id": deliver_id,
                "operator": operator,
            }
            for row in rows
        ],
    )


def mutate_product_rows(
    connection,
    batch,
    source_data_id,
    deliver_id,
    operator,
):
    if batch["operation"] == "rename":
        statement = text("""
            UPDATE products
            SET
                product_name = :product_name,
                version = version + 1,
                source_form = 'rename_form',
                source_data_id = :source_data_id,
                last_deliver_id = :deliver_id,
                updated_by = :operator,
                updated_at = CURRENT_TIMESTAMP
            WHERE
                product_no = :product_no
                AND version = :original_version
        """)
    elif batch["operation"] == "reactivate":
        statement = text("""
            UPDATE products
            SET
                product_status = 'active',
                version = version + 1,
                source_form = 'status_form',
                source_data_id = :source_data_id,
                last_deliver_id = :deliver_id,
                updated_by = :operator,
                updated_at = CURRENT_TIMESTAMP
            WHERE
                product_no = :product_no
                AND version = :original_version
        """)
    else:
        statement = text("""
            UPDATE products
            SET
                product_status = 'inactive',
                version = version + 1,
                source_form = 'status_form',
                source_data_id = :source_data_id,
                last_deliver_id = :deliver_id,
                updated_by = :operator,
                updated_at = CURRENT_TIMESTAMP
            WHERE
                product_no = :product_no
                AND version = :original_version
        """)

    for row in batch["rows"]:
        parameters = {
            "product_no": row["product_no"],
            "original_version": row["original_version"],
            "source_data_id": source_data_id,
            "deliver_id": deliver_id,
            "operator": operator,
        }
        if batch["operation"] == "rename":
            parameters["product_name"] = row["new_product_name"]
        result = connection.execute(statement, parameters)
        if result.rowcount != 1:
            raise InfrastructureError(
                "商品版本在事务处理中发生变化"
            )


def lock_event(connection, deliver_id):
    return connection.execute(
        text("""
            SELECT status, action, error_message
            FROM product_sync_events
            WHERE deliver_id = :deliver_id
            FOR UPDATE
        """),
        {"deliver_id": deliver_id},
    ).mappings().first()


def insert_processing_event(
    connection, deliver_id, batch, payload
):
    connection.execute(
        text("""
            INSERT INTO product_sync_events (
                deliver_id,
                action,
                source_data_id,
                product_no,
                status,
                request_payload
            ) VALUES (
                :deliver_id,
                :action,
                :source_data_id,
                NULL,
                'processing',
                :request_payload
            )
        """),
        {
            "deliver_id": deliver_id,
            "action": batch["operation"],
            "source_data_id": batch["source_data_id"],
            "request_payload": dump_json(payload),
        },
    )


def finish_event(
    connection,
    deliver_id,
    status,
    before_data,
    after_data,
    errors,
):
    connection.execute(
        text("""
            UPDATE product_sync_events
            SET
                status = :status,
                before_data = :before_data,
                after_data = :after_data,
                error_message = :error_message,
                processed_at = CURRENT_TIMESTAMP
            WHERE deliver_id = :deliver_id
        """),
        {
            "deliver_id": deliver_id,
            "status": status,
            "before_data": (
                dump_json(before_data)
                if before_data is not None
                else None
            ),
            "after_data": (
                dump_json(after_data)
                if after_data is not None
                else None
            ),
            "error_message": (
                "\n".join(errors)[:512] if errors else None
            ),
        },
    )


def fetch_batch_after(connection, product_nos):
    products = fetch_products_batch(
        connection, product_nos, for_update=False
    )
    return [
        products[product_no]
        for product_no in sorted(products)
    ]


def process_batch_event(
    batch, deliver_id, operator, payload
):
    product_nos = [
        row["product_no"] for row in batch["rows"]
    ]
    with write_engine.begin() as connection:
        existing_event = lock_event(connection, deliver_id)
        if existing_event is not None:
            return {
                "duplicate": True,
                "success": existing_event["status"] == "success",
                "errors": (
                    [existing_event["error_message"]]
                    if existing_event["error_message"]
                    else []
                ),
                "count": (
                    len(batch["rows"])
                    if existing_event["status"] == "success"
                    else 0
                ),
            }

        insert_processing_event(
            connection, deliver_id, batch, payload
        )
        current_products = fetch_products_for_update(
            connection, product_nos
        )
        errors = validate_database_state(
            batch, current_products
        )
        before_data = list(current_products.values())
        if errors:
            finish_event(
                connection,
                deliver_id,
                "failed",
                before_data,
                None,
                errors,
            )
            return {
                "duplicate": False,
                "success": False,
                "errors": errors,
                "count": 0,
            }

        if batch["action"] == "create":
            insert_product_rows(
                connection,
                batch["rows"],
                batch["source_data_id"],
                deliver_id,
                operator,
            )
        else:
            mutate_product_rows(
                connection,
                batch,
                batch["source_data_id"],
                deliver_id,
                operator,
            )

        after_data = fetch_batch_after(
            connection, product_nos
        )
        finish_event(
            connection,
            deliver_id,
            "success",
            before_data,
            after_data,
            [],
        )
        return {
            "duplicate": False,
            "success": True,
            "errors": [],
            "count": len(batch["rows"]),
            "data": json_safe(after_data),
        }


def result_field_mapping(form_name):
    environment_name = (
        f"JDY_{form_name.upper()}_RESULT_FIELD_MAP"
    )
    raw = os.getenv(environment_name, "").strip()
    if not raw:
        raise ConfigurationError(
            f"{environment_name}尚未配置"
        )
    try:
        mapping = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ConfigurationError(
            f"{environment_name}不是有效JSON"
        ) from exc
    required = {
        "sync_status",
        "success_count",
        "error_detail",
        "synced_at",
        "deliver_id",
    }
    if (
        not isinstance(mapping, dict)
        or not required.issubset(mapping)
        or not all(
            isinstance(mapping[key], str) and mapping[key]
            for key in required
        )
    ):
        raise ConfigurationError(
            f"{environment_name}缺少结果字段映射"
        )
    return mapping


def format_error_detail(total_count, errors):
    if not errors:
        return ""
    shown = errors[:20]
    lines = [
        f"本批次共{total_count}行，校验失败"
        f"{len(errors)}行，数据库未写入：",
        *shown,
    ]
    if len(errors) > len(shown):
        lines.append(f"另有{len(errors) - len(shown)}条错误")
    return "\n".join(lines)


def update_jdy_sync_result(
    form_name,
    data_id,
    status,
    count,
    errors,
    deliver_id,
    total_count=None,
):
    api_key = os.getenv("JDY_API_KEY", "")
    app_id = os.getenv("JDY_APP_ID", "")
    entry_id = os.getenv(
        f"JDY_{form_name.upper()}_ENTRY_ID", ""
    )
    if not all([api_key, app_id, entry_id, data_id]):
        raise ConfigurationError(
            "简道云API回写配置不完整"
        )
    fields = result_field_mapping(form_name)
    values = {
        "sync_status": status,
        "success_count": count,
        "error_detail": format_error_detail(
            total_count if total_count is not None else count,
            errors,
        ),
        "synced_at": datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z"),
        "deliver_id": deliver_id,
    }
    data = {
        fields[key]: {"value": value}
        for key, value in values.items()
    }
    timeout = (
        1.0,
        float(os.getenv("JDY_API_READ_TIMEOUT", "1.5")),
    )
    try:
        response = requests.post(
            "https://api.jiandaoyun.com/api/v5/"
            "app/entry/data/update",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "app_id": app_id,
                "entry_id": entry_id,
                "data_id": data_id,
                "data": data,
                "is_start_trigger": False,
            },
            timeout=timeout,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        raise InfrastructureError(
            "简道云同步结果回写失败"
        ) from exc


def handle_batch_webhook(
    form_name,
    action,
    secret_environment_name,
    mapping_environment_name,
):
    body, deliver_id, verification_error = (
        verify_jdy_webhook(secret_environment_name)
    )
    if verification_error is not None:
        return verification_error
    if body.get("op") != "data_create":
        return json_response(
            True,
            "已忽略非新增数据事件",
            ignored=True,
            deliver_id=deliver_id,
        )

    data = body.get("data")
    total_count = 0
    try:
        mapping = load_form_mapping(
            mapping_environment_name, form_name
        )
        if isinstance(data, dict):
            raw_rows = mapped_value(
                data,
                {"items": mapping["subform"]},
                "items",
            )
            if isinstance(raw_rows, list):
                total_count = len(raw_rows)
        batch = parse_batch_payload(data, action, mapping)
    except (BatchBusinessError, ConfigurationError) as exc:
        errors = (
            exc.errors
            if isinstance(exc, BatchBusinessError)
            else [str(exc)]
        )
        source_data_id = ""
        if isinstance(data, dict):
            source_data_id = str(
                unwrap_widget_value(data.get("_id") or "")
                or ""
            )[:64]
        if source_data_id:
            try:
                update_jdy_sync_result(
                    form_name,
                    source_data_id,
                    "同步失败",
                    0,
                    errors,
                    deliver_id,
                    total_count=total_count,
                )
            except (ConfigurationError, InfrastructureError):
                logger.exception(
                    "Failed to write validation result"
                )
                return json_response(
                    False, "同步结果回写失败", 503
                )
        return json_response(
            True,
            "批次校验失败",
            business_success=False,
            errors=errors,
            deliver_id=deliver_id,
        )

    operator = get_operator(data)
    try:
        result = process_batch_event(
            batch, deliver_id, operator, body
        )
        update_jdy_sync_result(
            form_name,
            batch["source_data_id"],
            "同步成功" if result["success"] else "同步失败",
            result["count"],
            result["errors"],
            deliver_id,
            total_count=len(batch["rows"]),
        )
    except (
        SQLAlchemyError,
        InfrastructureError,
        ConfigurationError,
    ):
        logger.exception(
            "Batch synchronization failed: %s", deliver_id
        )
        return json_response(
            False,
            "商品同步服务暂时不可用",
            503,
            deliver_id=deliver_id,
        )

    return json_response(
        True,
        "商品同步成功"
        if result["success"]
        else "批次校验失败",
        business_success=result["success"],
        duplicate=result["duplicate"],
        success_count=result["count"],
        errors=result["errors"],
        deliver_id=deliver_id,
    )


@app.after_request
def add_response_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    if request.path.startswith("/v1/products/"):
        response.headers["Access-Control-Allow-Origin"] = os.getenv(
            "CORS_ALLOW_ORIGIN", "*"
        )
        response.headers["Access-Control-Allow-Headers"] = (
            "Content-Type, Authorization"
        )
        response.headers["Access-Control-Allow-Methods"] = (
            "POST, OPTIONS"
        )
        response.headers["Access-Control-Max-Age"] = "3600"
    return response


@app.get("/health")
def health():
    authentication_error = check_read_token()
    if authentication_error is not None:
        return authentication_error
    try:
        with read_engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return json_response(True, database="connected")
    except SQLAlchemyError:
        logger.exception("Database health check failed")
        return json_response(
            False,
            "数据库暂时不可用",
            503,
            database="unavailable",
        )


def lookup_product_response(include_inactive):
    if request.method == "OPTIONS":
        return "", 204
    authentication_error = check_read_token()
    if authentication_error is not None:
        return authentication_error
    payload = request.get_json(silent=True) or {}
    try:
        product_no = normalize_text(
            payload.get("product_no"),
            "Product No",
            PRODUCT_NO_MAX_LENGTH,
            True,
        )
    except ValueError as exc:
        return json_response(
            False, str(exc), 400, found=False, data={}
        )
    try:
        with read_engine.connect() as connection:
            product = fetch_product(
                connection,
                product_no,
                include_inactive,
                False,
            )
    except SQLAlchemyError:
        logger.exception("Product lookup failed")
        return json_response(
            False,
            "商品查询服务暂时不可用",
            503,
            found=False,
            data={},
        )
    if product is None:
        return json_response(
            True,
            "未找到该商品",
            found=False,
            data={
                "product_no": product_no,
                "product_name": "",
                "product_status": "",
                "updated_at": None,
                "version": None,
            },
        )
    return json_response(
        True, found=True, data=json_safe(product)
    )


@app.route(
    "/v1/products/lookup", methods=["POST", "OPTIONS"]
)
def lookup_product():
    return lookup_product_response(False)


@app.route(
    "/v1/products/maintenance-lookup",
    methods=["POST", "OPTIONS"],
)
def maintenance_lookup_product():
    return lookup_product_response(True)


@app.post("/v1/webhooks/jdy/products/batch-create")
def create_products_from_jdy():
    return handle_batch_webhook(
        "create",
        "create",
        "JDY_CREATE_SECRET",
        "JDY_CREATE_FORM_MAP",
    )


@app.post("/v1/webhooks/jdy/products/batch-rename")
def rename_products_from_jdy():
    return handle_batch_webhook(
        "rename",
        "rename",
        "JDY_RENAME_SECRET",
        "JDY_RENAME_FORM_MAP",
    )


@app.post("/v1/webhooks/jdy/products/batch-status")
def update_product_status_from_jdy():
    return handle_batch_webhook(
        "status",
        "status",
        "JDY_STATUS_SECRET",
        "JDY_STATUS_FORM_MAP",
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=9000)
