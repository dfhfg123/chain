"""File parsing, field mapping, unit conversion and standardized import/ETL."""
from __future__ import annotations

import csv
import json
import re
import uuid
from collections import deque
from datetime import date, datetime
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from .. import config, db
from . import data_env
from ..util import (
    clean_code,
    clean_text,
    dumps,
    loads,
    now_iso,
    parse_bool,
    parse_date,
    parse_number,
)

UNIT_ALIASES = {
    "pcs": "件",
    "pc": "件",
    "个": "件",
    "件": "件",
    "kg": "kg",
    "kgs": "kg",
    "千克": "kg",
    "公斤": "kg",
    "g": "g",
    "克": "g",
    "ton": "吨",
    "t": "吨",
    "吨": "吨",
    "box": "盒",
    "盒": "盒",
    "ctn": "箱",
    "箱": "箱",
}


def normalize_unit(unit: Any) -> str | None:
    s = clean_text(unit)
    if not s:
        return None
    key = s.lower()
    return UNIT_ALIASES.get(key, s)


# ---------------------------------------------------------------------------
# Dataset definitions (mapping UI is driven by this)
# ---------------------------------------------------------------------------
def _f(key: str, label: str, required: bool = False, ftype: str = "text", aliases: list[str] | None = None, help: str = "") -> dict:
    al = aliases or []
    al = list(dict.fromkeys([key, label] + al))
    return {"key": key, "label": label, "required": required, "type": ftype, "aliases": al, "help": help}


DATASETS: dict[str, dict] = {
    "factories": {
        "key": "factories",
        "label": "工厂 / 组织",
        "description": "制造工厂或组织节点主数据。",
        "key_fields": ["code"],
        "fields": [
            _f("code", "工厂编码", True, aliases=["工厂代码", "编码", "factory_code", "工厂编号"]),
            _f("name", "工厂名称", True, aliases=["名称", "factory_name", "工厂"]),
            _f("location", "所在地", False, aliases=["地点", "城市", "地区"]),
        ],
    },
    "warehouses": {
        "key": "warehouses",
        "label": "仓库",
        "description": "仓库主数据，需关联工厂；shareable 表示库存是否可参与工厂共享池。",
        "key_fields": ["code"],
        "fields": [
            _f("code", "仓库编码", True, aliases=["仓库代码", "编码", "warehouse_code", "仓库编号"]),
            _f("name", "仓库名称", True, aliases=["名称", "warehouse_name"]),
            _f("factory_code", "所属工厂编码", True, aliases=["工厂编码", "factory_code", "工厂"]),
            _f("shareable", "是否可共享库存", False, "bool", aliases=["共享", "可共享", "is_shared", "shareable"], help="1/是/true 表示参与工厂共享库存池；0/否 表示不参与 MRP 共享池"),
        ],
    },
    "products": {
        "key": "products",
        "label": "产品 / 成品",
        "description": "可销售或由生产计划驱动的成品主数据。",
        "key_fields": ["code"],
        "fields": [
            _f("code", "产品编码", True, aliases=["产品代码", "物料编码", "product_code", "产品编号"]),
            _f("name", "产品名称", True, aliases=["名称", "product_name", "品名"]),
            _f("category", "产品分类", False, aliases=["分类", "类别", "category"]),
            _f("unit", "计量单位", True, aliases=["单位", "unit", "基本单位"]),
        ],
    },
    "materials": {
        "key": "materials",
        "label": "原材料 / 物料",
        "description": "物料主数据，可维护安全库存与采购提前期；缺失时 MRP 会明确标记参数缺失。",
        "key_fields": ["code"],
        "fields": [
            _f("code", "物料编码", True, aliases=["物料代码", "原材料编码", "material_code", "物料编号"]),
            _f("name", "物料名称", True, aliases=["名称", "material_name", "品名"]),
            _f("category", "物料分类", False, aliases=["分类", "类别", "category"]),
            _f("unit", "计量单位", True, aliases=["单位", "unit", "基本单位"]),
            _f("safety_stock", "安全库存", False, "number", aliases=["安全库存量", "safety_stock", "库存下限"]),
            _f("lead_time_days", "采购提前期(天)", False, "number", aliases=["提前期", "采购提前期", "lead_time", "lead_time_days"]),
        ],
    },
    "suppliers": {
        "key": "suppliers",
        "label": "供应商",
        "description": "供应商主数据。",
        "key_fields": ["code"],
        "fields": [
            _f("code", "供应商编码", True, aliases=["供应商代码", "supplier_code", "供应商编号"]),
            _f("name", "供应商名称", True, aliases=["名称", "supplier_name"]),
            _f("contact", "联系人/联系方式", False, aliases=["联系方式", "联系人", "contact"]),
        ],
    },
    "customers": {
        "key": "customers",
        "label": "客户",
        "description": "客户主数据。",
        "key_fields": ["code"],
        "fields": [
            _f("code", "客户编码", True, aliases=["客户代码", "customer_code", "客户编号"]),
            _f("name", "客户名称", True, aliases=["名称", "customer_name"]),
        ],
    },
    "sales_orders": {
        "key": "sales_orders",
        "label": "销售订单",
        "description": "销售订单行；交付数量/日期用于履约与准时交付分析。重复导入同一订单行会更新而非累加。",
        "key_fields": ["order_no", "line_no"],
        "fields": [
            _f("order_no", "订单号", True, aliases=["订单编号", "销售订单号", "order_no", "so_no"]),
            _f("line_no", "订单行号", False, aliases=["行号", "行项目", "line_no", "line"]),
            _f("customer_code", "客户编码", True, aliases=["客户代码", "customer_code", "客户"]),
            _f("product_code", "产品编码", True, aliases=["产品代码", "product_code", "产品"]),
            _f("order_date", "下单日期", True, "date", aliases=["订单日期", "order_date"]),
            _f("required_date", "要求交付日期", True, "date", aliases=["需求日期", "承诺交付日", "required_date", "due_date"]),
            _f("ordered_qty", "订单数量", True, "number", aliases=["订购数量", "订单量", "ordered_qty", "qty"]),
            _f("delivered_qty", "已交付数量", False, "number", aliases=["交付数量", "已交数量", "delivered_qty"]),
            _f("delivery_date", "实际交付日期", False, "date", aliases=["交付日期", "完成日期", "delivery_date"]),
            _f("unit", "单位", False, aliases=["计量单位", "unit"], help="缺省使用产品主数据单位"),
        ],
    },
    "production_plans": {
        "key": "production_plans",
        "label": "生产计划",
        "description": "生产计划与合格产出；MRP 仅使用 confirmed/approved 状态的计划。",
        "key_fields": ["plan_no", "factory_code", "product_code", "plan_date"],
        "fields": [
            _f("plan_no", "计划号", True, aliases=["生产计划号", "计划编号", "plan_no"]),
            _f("factory_code", "工厂编码", True, aliases=["工厂代码", "factory_code", "工厂"]),
            _f("product_code", "产品编码", True, aliases=["产品代码", "product_code", "产品"]),
            _f("plan_date", "计划日期", True, "date", aliases=["计划日", "生产日期", "plan_date"]),
            _f("planned_qty", "计划数量", True, "number", aliases=["计划产量", "planned_qty", "plan_qty"]),
            _f("actual_qty", "实际合格产量", False, "number", aliases=["实际产量", "合格产量", "actual_qty"]),
            _f("status", "计划状态", False, aliases=["状态", "status"], help="confirmed / approved / draft / cancelled，缺省 confirmed"),
            _f("unit", "单位", False, aliases=["计量单位", "unit"]),
        ],
    },
    "bom": {
        "key": "bom",
        "label": "BOM 物料清单",
        "description": "单层 BOM：产品单位数量所需组件物料用量、损耗率与有效期。",
        "key_fields": ["product_code", "material_code", "effective_from"],
        "fields": [
            _f("product_code", "产品编码", True, aliases=["产品代码", "成品编码", "product_code"]),
            _f("material_code", "物料编码", True, aliases=["物料代码", "组件编码", "material_code"]),
            _f("qty_per", "单位用量", True, "number", aliases=["用量", "单耗", "qty_per", "quantity_per"]),
            _f("scrap_rate", "损耗率", False, "number", aliases=["损耗", "报废率", "scrap_rate"], help="小数形式，如 0.02；若输入 2 将按 2% 处理并提示"),
            _f("effective_from", "生效日期", False, "date", aliases=["生效日", "有效期起", "effective_from"]),
            _f("effective_to", "失效日期", False, "date", aliases=["失效日", "有效期止", "effective_to"]),
            _f("unit", "用量单位", False, aliases=["单位", "unit"], help="缺省使用物料主数据单位"),
        ],
    },
    "inventory": {
        "key": "inventory",
        "label": "库存快照",
        "description": "按日期、工厂、仓库和物料/产品的库存快照；可用库存 = 在手 - 预留 - 冻结。",
        "key_fields": ["snapshot_date", "warehouse_code", "item_code"],
        "fields": [
            _f("snapshot_date", "快照日期", True, "date", aliases=["库存日期", "日期", "snapshot_date"]),
            _f("factory_code", "工厂编码", True, aliases=["工厂代码", "factory_code", "工厂"]),
            _f("warehouse_code", "仓库编码", True, aliases=["仓库代码", "warehouse_code", "仓库"]),
            _f("item_code", "物料/产品编码", True, aliases=["物料编码", "产品编码", "item_code", "编码"]),
            _f("item_type", "物料类型", False, aliases=["类型", "item_type"], help="material 或 product，缺省自动识别"),
            _f("unit", "单位", False, aliases=["计量单位", "unit"]),
            _f("on_hand_qty", "在手数量", True, "number", aliases=["在库数量", "库存数量", "on_hand_qty", "on_hand"]),
            _f("reserved_qty", "预留数量", False, "number", aliases=["预留", "reserved_qty", "reserved"]),
            _f("frozen_qty", "冻结/质检不可用数量", False, "number", aliases=["冻结数量", "frozen_qty", "frozen"]),
        ],
    },
    "purchase_orders": {
        "key": "purchase_orders",
        "label": "采购订单与收货",
        "description": "采购订单行、承诺到货日、合格收货量、拒收量与收货日期；未关闭订单未交合格量参与 MRP 在途。",
        "key_fields": ["po_no", "line_no"],
        "fields": [
            _f("po_no", "采购订单号", True, aliases=["采购单号", "采购订单", "po_no"]),
            _f("line_no", "采购行号", False, aliases=["行号", "行项目", "line_no"]),
            _f("supplier_code", "供应商编码", True, aliases=["供应商代码", "supplier_code", "供应商"]),
            _f("factory_code", "收货工厂编码", True, aliases=["工厂编码", "factory_code", "工厂"]),
            _f("material_code", "物料编码", True, aliases=["物料代码", "material_code", "物料"]),
            _f("order_date", "采购下单日期", True, "date", aliases=["订单日期", "order_date"]),
            _f("promised_date", "承诺到货日期", True, "date", aliases=["承诺日期", "预计到货日", "promised_date"]),
            _f("ordered_qty", "订购数量", True, "number", aliases=["采购数量", "订单数量", "ordered_qty"]),
            _f("qualified_received_qty", "合格收货量", False, "number", aliases=["已收数量", "合格收货", "qualified_received_qty", "received_qty"]),
            _f("rejected_qty", "拒收量", False, "number", aliases=["拒收数量", "不合格数量", "rejected_qty"]),
            _f("receipt_date", "完成合格收货日期", False, "date", aliases=["收货日期", "到货日期", "receipt_date"]),
            _f("status", "订单状态", False, aliases=["状态", "status"], help="open / confirmed / closed / cancelled，缺省自动判断"),
            _f("unit", "单位", False, aliases=["计量单位", "unit"]),
        ],
    },
    "external_indicators": {
        "key": "external_indicators",
        "label": "外部行业指标（数据点）",
        "description": "公开外部指标数据点；仅作补充参考，不代表企业真实运营数据。",
        "key_fields": ["source_code", "indicator_code", "observation_date"],
        "fields": [
            _f("indicator_code", "指标编码", True, aliases=["指标代码", "indicator_code"]),
            _f("indicator_name", "指标名称", True, aliases=["指标名", "indicator_name"]),
            _f("observation_date", "观测日期/期间", True, "date", aliases=["观测时间", "日期", "observation_date"]),
            _f("value", "数值", True, "number", aliases=["值", "value"]),
            _f("unit", "单位", False, aliases=["计量单位", "unit"]),
            _f("source_name", "来源名称", False, aliases=["来源", "source_name"]),
            _f("source_url", "来源链接", False, aliases=["来源网址", "source_url"]),
            _f("source_code", "来源编码", False, aliases=["source_code"]),
        ],
    },
}

DATASET_ORDER = [
    "factories",
    "warehouses",
    "products",
    "materials",
    "suppliers",
    "customers",
    "bom",
    "sales_orders",
    "production_plans",
    "inventory",
    "purchase_orders",
    "external_indicators",
]


def datasets_meta() -> list[dict]:
    return [DATASETS[k] for k in DATASET_ORDER]


# ---------------------------------------------------------------------------
# Unit conversion
# ---------------------------------------------------------------------------
def unit_factor(conn, from_unit: str, to_unit: str) -> float | None:
    if from_unit == to_unit:
        return 1.0
    rows = conn.execute("SELECT from_unit, to_unit, factor FROM unit_conversions").fetchall()
    graph: dict[str, list[tuple[str, float]]] = {}
    for r in rows:
        a, b, f = r["from_unit"], r["to_unit"], float(r["factor"])
        graph.setdefault(a, []).append((b, f))
        if f != 0:
            graph.setdefault(b, []).append((a, 1.0 / f))
    q = deque([(from_unit, 1.0)])
    seen = {from_unit}
    while q:
        cur, acc = q.popleft()
        for nxt, f in graph.get(cur, []):
            if nxt == to_unit:
                return acc * f
            if nxt not in seen:
                seen.add(nxt)
                q.append((nxt, acc * f))
    return None


def convert_quantity(conn, qty: float | None, from_unit: str | None, to_unit: str | None) -> tuple[float | None, str | None]:
    """Returns (converted_qty, error). If qty is None returns (None, None)."""
    if qty is None:
        return None, None
    fu = normalize_unit(from_unit)
    tu = normalize_unit(to_unit)
    if not fu or not tu:
        return None, "计量单位缺失"
    known = {r["code"] for r in conn.execute("SELECT code FROM units").fetchall()}
    if fu not in known:
        return None, f"未知单位：{fu}"
    if tu not in known:
        return None, f"未知单位：{tu}"
    factor = unit_factor(conn, fu, tu)
    if factor is None:
        return None, f"单位无法换算：{fu} → {tu}"
    return qty * factor, None


# ---------------------------------------------------------------------------
# Upload / preview / mapping suggestion
# ---------------------------------------------------------------------------
def _upload_meta_path(file_id: str) -> Path:
    return config.uploads_dir() / f"{file_id}.json"


def save_upload(filename: str, content: bytes) -> dict:
    ext = Path(filename).suffix.lower()
    file_id = uuid.uuid4().hex
    path = config.uploads_dir() / f"{file_id}{ext}"
    path.write_bytes(content)
    meta = {
        "file_id": file_id,
        "filename": filename,
        "ext": ext,
        "size": len(content),
        "path": str(path),
        "uploaded_at": now_iso(),
    }
    _upload_meta_path(file_id).write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return meta


def get_upload_meta(file_id: str) -> dict:
    p = _upload_meta_path(file_id)
    if not p.exists():
        raise ValueError("上传文件不存在或已过期，请重新上传")
    return json.loads(p.read_text(encoding="utf-8"))


def _read_csv_rows(path: Path) -> list[list[Any]]:
    raw = path.read_bytes()
    text = None
    for enc in ("utf-8-sig", "gb18030", "utf-8", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError("无法识别 CSV 文件编码")
    if not text.strip():
        raise ValueError("CSV 文件为空")
    # detect delimiter
    sample = text[:4096]
    delimiter = ","
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delimiter = dialect.delimiter
    except Exception:
        delimiter = "," if sample.count(",") >= sample.count(";") else ";"
    reader = csv.reader(text.splitlines(), delimiter=delimiter)
    return [row for row in reader]


def _read_xlsx_sheet_names(path: Path) -> list[str]:
    try:
        wb = load_workbook(path, read_only=True, data_only=True)
        names = list(wb.sheetnames)
        wb.close()
        return names
    except Exception as exc:
        raise ValueError(f"无法解析 XLSX 文件：{exc}")


def _read_xlsx_rows(path: Path, sheet_name: str) -> list[list[Any]]:
    try:
        wb = load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:
        raise ValueError(f"无法解析 XLSX 文件：{exc}")
    try:
        if sheet_name not in wb.sheetnames:
            raise ValueError(f"工作表不存在：{sheet_name}")
        ws = wb[sheet_name]
        rows = []
        for row in ws.iter_rows(values_only=True):
            rows.append(list(row))
        return rows
    finally:
        wb.close()


def list_sheets(file_id: str) -> list[str]:
    meta = get_upload_meta(file_id)
    path = Path(meta["path"])
    if meta["ext"] == ".csv":
        return ["CSV"]
    if meta["ext"] == ".xlsx":
        return _read_xlsx_sheet_names(path)
    raise ValueError("仅支持 .csv 与 .xlsx 文件")


def _load_matrix(file_id: str, sheet_name: str | None) -> tuple[list[str], list[list[Any]], list[str]]:
    meta = get_upload_meta(file_id)
    path = Path(meta["path"])
    warnings: list[str] = []
    if meta["ext"] == ".csv":
        matrix = _read_csv_rows(path)
        sheet = "CSV"
        # remove fully empty rows
        matrix = [r for r in matrix if any(clean_text(c) != "" for c in r)]
    elif meta["ext"] == ".xlsx":
        sheets = _read_xlsx_sheet_names(path)
        sheet = sheet_name or sheets[0]
        if sheet not in sheets:
            raise ValueError(f"工作表不存在：{sheet}")
        matrix = _read_xlsx_rows(path, sheet)
        matrix = [r for r in matrix if any(clean_text(c) != "" for c in r)]
    else:
        raise ValueError("仅支持 .csv 与 .xlsx 文件")
    if len(matrix) < 2:
        raise ValueError("文件缺少表头或数据行")
    raw_header = matrix[0]
    headers: list[str] = []
    seen: dict[str, int] = {}
    for idx, cell in enumerate(raw_header):
        name = clean_text(cell) or f"列{idx + 1}"
        if name in seen:
            seen[name] += 1
            warnings.append(f"表头存在重复列名“{name}”，已重命名为 {name}_{seen[name]}")
            name = f"{name}_{seen[name]}"
        else:
            seen[name] = 0
        headers.append(name)
    rows: list[list[Any]] = []
    for row in matrix[1:]:
        padded = list(row) + [None] * max(0, len(headers) - len(row))
        rows.append(padded[: len(headers)])
    return headers, rows, warnings


def _guess_type(values: list[Any]) -> str:
    sample = [v for v in values if clean_text(v) != ""][:20]
    if not sample:
        return "text"
    dates = sum(1 for v in sample if parse_date(v) is not None)
    numbers = sum(1 for v in sample if isinstance(v, (int, float)) and not isinstance(v, bool) or parse_number(v) is not None and parse_date(v) is None)
    if dates == len(sample):
        return "date"
    if numbers == len(sample):
        return "number"
    return "text"


def preview_file(file_id: str, sheet_name: str | None = None, sample_limit: int = 50) -> dict:
    meta = get_upload_meta(file_id)
    sheets = list_sheets(file_id)
    sheet = sheet_name or ("CSV" if meta["ext"] == ".csv" else sheets[0])
    headers, rows, warnings = _load_matrix(file_id, sheet)
    columns_meta = []
    for i, h in enumerate(headers):
        cols = [r[i] for r in rows[:100]]
        columns_meta.append({"name": h, "index": i, "guessed_type": _guess_type(cols)})
    return {
        "file_id": file_id,
        "filename": meta["filename"],
        "ext": meta["ext"],
        "size": meta["size"],
        "sheets": sheets,
        "sheet_name": sheet,
        "columns": columns_meta,
        "row_count": len(rows),
        "sample_rows": rows[:sample_limit],
        "warnings": warnings,
    }


def _norm_col(s: str) -> str:
    s = s.lower()
    s = re.sub(r"[\s_\-（）()\[\]【】:：/\\]+", "", s)
    return s


def suggest_mapping(dataset_type: str, columns: list[str]) -> dict[str, str | None]:
    ds = DATASETS.get(dataset_type)
    if not ds:
        raise ValueError("未知数据集类型")
    field_alias_norm: dict[str, list[str]] = {}
    for f in ds["fields"]:
        field_alias_norm[f["key"]] = [_norm_col(a) for a in f["aliases"] if clean_text(a)]
    pairs: list[tuple[int, str, str]] = []
    for f in ds["fields"]:
        for col in columns:
            nc = _norm_col(col)
            if not nc:
                continue
            score = 0
            for alias in field_alias_norm[f["key"]]:
                if nc == alias:
                    score = max(score, 100)
                elif alias and len(alias) >= 2 and (alias in nc or nc in alias):
                    score = max(score, 60 + min(len(alias), 10))
            if score:
                pairs.append((score, f["key"], col))
    pairs.sort(key=lambda x: (-x[0], x[1], x[2]))
    used_fields: set[str] = set()
    used_cols: set[str] = set()
    mapping: dict[str, str | None] = {f["key"]: None for f in ds["fields"]}
    for score, fk, col in pairs:
        if fk in used_fields or col in used_cols:
            continue
        mapping[fk] = col
        used_fields.add(fk)
        used_cols.add(col)
    return mapping


def validate_mapping(dataset_type: str, mapping: dict[str, str | None], columns: list[str]) -> dict:
    ds = DATASETS.get(dataset_type)
    if not ds:
        raise ValueError("未知数据集类型")
    colset = set(columns)
    missing: list[str] = []
    invalid: list[str] = []
    for f in ds["fields"]:
        col = mapping.get(f["key"])
        if f["required"]:
            if not col:
                missing.append(f["label"])
            elif col not in colset:
                invalid.append(f["label"])
    for k, v in mapping.items():
        if v and v not in colset:
            if v not in invalid:
                invalid.append(f"{k}: {v}")
    return {
        "valid": not missing and not invalid,
        "missing": missing,
        "invalid_columns": invalid,
        "required_fields": [f["label"] for f in ds["fields"] if f["required"]],
    }


# ---------------------------------------------------------------------------
# Import execution (ETL)
# ---------------------------------------------------------------------------
class RowError(Exception):
    pass


def _norm_status(value: Any, allowed: dict[str, str], default: str) -> str:
    raw = clean_text(value).lower()
    if not raw:
        return default
    return allowed.get(raw, raw if raw in allowed.values() else default)


def _parse_required_date(row: dict, key: str, label: str) -> str:
    d = parse_date(row.get(key))
    if d is None:
        raise RowError(f"{label}缺失或格式无法解析：{row.get(key)!r}")
    return d.isoformat()


def _parse_required_num(row: dict, key: str, label: str, positive: bool = False) -> float:
    n = parse_number(row.get(key))
    if n is None:
        raise RowError(f"{label}缺失或不是数字：{row.get(key)!r}")
    if positive and n <= 0:
        raise RowError(f"{label}必须大于 0：{n}")
    if not positive and n < 0:
        raise RowError(f"{label}不能为负数：{n}")
    return n


def _mapped_row(columns: list[str], row_cells: list[Any], mapping: dict[str, str | None]) -> dict:
    idx = {c: i for i, c in enumerate(columns)}
    out = {}
    for field, col in mapping.items():
        if col and col in idx:
            i = idx[col]
            out[field] = row_cells[i] if i < len(row_cells) else None
        else:
            out[field] = None
    return out


def _master_exists(conn, table: str, code: str) -> dict | None:
    r = conn.execute(f"SELECT * FROM {table} WHERE code=?", (code,)).fetchone()
    return dict(r) if r else None


def process_import_task(conn, task_id: int, params: dict, log_fn) -> dict:
    batch_id = int(params["batch_id"])
    file_id = params["file_id"]
    sheet_name = params.get("sheet_name")
    dataset_type = params["dataset_type"]
    mapping = params["mapping"]
    is_simulated = 1 if params.get("is_simulated") else 0

    batch = conn.execute("SELECT * FROM import_batches WHERE id=?", (batch_id,)).fetchone()
    if not batch:
        raise RuntimeError("导入批次不存在")
    headers, rows, parse_warnings = _load_matrix(file_id, sheet_name)
    val = validate_mapping(dataset_type, mapping, headers)
    if not val["valid"]:
        raise RuntimeError("字段映射无效：" + "; ".join(val["missing"] + val["invalid_columns"]))
    ds = DATASETS[dataset_type]
    key_fields = ds["key_fields"]

    inserted = updated = skipped = duplicates = 0
    warnings: list[str] = list(parse_warnings)
    errors: list[str] = []
    seen_keys: set[str] = set()
    ts = now_iso()

    def warn(msg: str) -> None:
        if len(warnings) < 300:
            warnings.append(msg)

    for idx, cells in enumerate(rows, start=2):  # row 2 in file
        rec = _mapped_row(headers, cells, mapping)
        if all(clean_text(v) == "" for v in rec.values()):
            continue
        # Duplicate detection BEFORE any database write, so repeated lines never overwrite counts.
        pre_key = _raw_business_key(dataset_type, rec)
        if pre_key is not None:
            key_str = "|".join(str(p) for p in pre_key)
            if key_str in seen_keys:
                duplicates += 1
                warn(f"第 {idx} 行：文件内重复记录（业务键 {key_str}），已跳过")
                skipped += 1
                continue
            seen_keys.add(key_str)
        try:
            key_parts = []
            # determine business key after normalization per dataset below
            if dataset_type == "factories":
                code = clean_code(rec.get("code"))
                if not code:
                    raise RowError("工厂编码不能为空")
                name = clean_text(rec.get("name"))
                if not name:
                    raise RowError("工厂名称不能为空")
                action = _upsert(conn, "factories", "code", {"code": code, "name": name, "location": clean_text(rec.get("location")) or None}, is_simulated, batch_id, ts)
                key_parts = [code]
            elif dataset_type == "warehouses":
                code = clean_code(rec.get("code"))
                name = clean_text(rec.get("name"))
                fcode = clean_code(rec.get("factory_code"))
                if not code or not name or not fcode:
                    raise RowError("仓库编码/名称/工厂编码不能为空")
                if not _master_exists(conn, "factories", fcode):
                    raise RowError(f"未知工厂编码：{fcode}（请先导入「工厂」主数据）")
                action = _upsert(conn, "warehouses", "code", {"code": code, "name": name, "factory_code": fcode, "shareable": 1 if parse_bool(rec.get("shareable"), True) else 0}, is_simulated, batch_id, ts)
                key_parts = [code]
            elif dataset_type in ("products", "materials"):
                code = clean_code(rec.get("code"))
                name = clean_text(rec.get("name"))
                if not code or not name:
                    raise RowError("编码与名称不能为空")
                unit = normalize_unit(rec.get("unit"))
                if not unit:
                    raise RowError("计量单位不能为空")
                if not conn.execute("SELECT 1 FROM units WHERE code=?", (unit,)).fetchone():
                    raise RowError(f"未知计量单位：{unit}")
                if dataset_type == "products":
                    action = _upsert(conn, "products", "code", {"code": code, "name": name, "category": clean_text(rec.get("category")) or None, "unit": unit}, is_simulated, batch_id, ts)
                else:
                    ss = parse_number(rec.get("safety_stock"))
                    lt = parse_number(rec.get("lead_time_days"))
                    if ss is not None and ss < 0:
                        raise RowError("安全库存不能为负数")
                    if lt is not None and lt < 0:
                        raise RowError("采购提前期不能为负数")
                    action = _upsert(conn, "materials", "code", {"code": code, "name": name, "category": clean_text(rec.get("category")) or None, "unit": unit, "safety_stock": ss, "lead_time_days": lt}, is_simulated, batch_id, ts)
                key_parts = [code]
            elif dataset_type == "suppliers":
                code = clean_code(rec.get("code"))
                name = clean_text(rec.get("name"))
                if not code or not name:
                    raise RowError("供应商编码与名称不能为空")
                action = _upsert(conn, "suppliers", "code", {"code": code, "name": name, "contact": clean_text(rec.get("contact")) or None}, is_simulated, batch_id, ts)
                key_parts = [code]
            elif dataset_type == "customers":
                code = clean_code(rec.get("code"))
                name = clean_text(rec.get("name"))
                if not code or not name:
                    raise RowError("客户编码与名称不能为空")
                action = _upsert(conn, "customers", "code", {"code": code, "name": name}, is_simulated, batch_id, ts)
                key_parts = [code]
            elif dataset_type == "sales_orders":
                order_no = clean_code(rec.get("order_no"))
                line_no = clean_code(rec.get("line_no")) or "1"
                customer = clean_code(rec.get("customer_code"))
                product_code = clean_code(rec.get("product_code"))
                if not order_no or not customer or not product_code:
                    raise RowError("订单号/客户编码/产品编码不能为空")
                if not _master_exists(conn, "customers", customer):
                    raise RowError(f"未知客户编码：{customer}（请先导入「客户」主数据）")
                prod = _master_exists(conn, "products", product_code)
                if not prod:
                    raise RowError(f"未知产品编码：{product_code}（请先导入「产品」主数据）")
                order_date = _parse_required_date(rec, "order_date", "下单日期")
                required_date = _parse_required_date(rec, "required_date", "要求交付日期")
                ordered = _parse_required_num(rec, "ordered_qty", "订单数量", positive=True)
                delivered = parse_number(rec.get("delivered_qty"))
                delivered = 0.0 if delivered is None else delivered
                if delivered < 0:
                    raise RowError("已交付数量不能为负数")
                delivery_date = parse_date(rec.get("delivery_date"))
                unit = normalize_unit(rec.get("unit")) or prod["unit"]
                so_std, e1 = convert_quantity(conn, ordered, unit, prod["unit"])
                sd_std, e2 = convert_quantity(conn, delivered, unit, prod["unit"])
                row_warn: list[str] = []
                if e1 or e2:
                    row_warn.append(f"订单 {order_no}/{line_no} 单位问题：{e1 or e2}，该行数量不参与指标计算")
                if delivered >= ordered and delivery_date is None:
                    row_warn.append(f"订单 {order_no}/{line_no} 已交付完成但缺少实际交付日期，无法判断准时性")
                rec_data = {
                    "order_no": order_no, "line_no": line_no, "customer_code": customer, "product_code": product_code,
                    "order_date": order_date, "required_date": required_date, "ordered_qty": ordered,
                    "delivered_qty": delivered, "delivery_date": delivery_date.isoformat() if delivery_date else None,
                    "unit": unit, "standard_ordered_qty": so_std, "standard_delivered_qty": sd_std,
                    "base_unit": prod["unit"], "etl_warnings": dumps(row_warn) if row_warn else None,
                }
                action = _upsert(conn, "sales_orders", ["order_no", "line_no"], rec_data, is_simulated, batch_id, ts)
                for w in row_warn:
                    warn(f"第 {idx} 行：{w}")
                key_parts = [order_no, line_no]
            elif dataset_type == "production_plans":
                plan_no = clean_code(rec.get("plan_no"))
                fcode = clean_code(rec.get("factory_code"))
                product_code = clean_code(rec.get("product_code"))
                if not plan_no or not fcode or not product_code:
                    raise RowError("计划号/工厂编码/产品编码不能为空")
                if not _master_exists(conn, "factories", fcode):
                    raise RowError(f"未知工厂编码：{fcode}（请先导入「工厂」主数据）")
                prod = _master_exists(conn, "products", product_code)
                if not prod:
                    raise RowError(f"未知产品编码：{product_code}（请先导入「产品」主数据）")
                plan_date = _parse_required_date(rec, "plan_date", "计划日期")
                planned = _parse_required_num(rec, "planned_qty", "计划数量", positive=True)
                actual = parse_number(rec.get("actual_qty"))
                if actual is not None and actual < 0:
                    raise RowError("实际产量不能为负数")
                raw_status = clean_text(rec.get("status")).lower()
                status_map = {
                    "confirmed": "confirmed", "approved": "approved", "draft": "draft", "cancelled": "cancelled",
                    "已确认": "confirmed", "确认": "confirmed", "批准": "approved", "已批准": "approved",
                    "草稿": "draft", "已取消": "cancelled", "取消": "cancelled", "canceled": "cancelled",
                }
                status = status_map.get(raw_status, "confirmed")
                if raw_status and raw_status not in status_map:
                    warn(f"第 {idx} 行：未识别计划状态 {raw_status!r}，按 confirmed 处理")
                unit = normalize_unit(rec.get("unit")) or prod["unit"]
                sp, e1 = convert_quantity(conn, planned, unit, prod["unit"])
                sa, e2 = convert_quantity(conn, actual, unit, prod["unit"]) if actual is not None else (None, None)
                row_warn = []
                if e1 or e2:
                    row_warn.append(f"计划 {plan_no} 单位问题：{e1 or e2}，数量不参与计算")
                rec_data = {
                    "plan_no": plan_no, "factory_code": fcode, "product_code": product_code, "plan_date": plan_date,
                    "planned_qty": planned, "actual_qty": actual, "status": status, "unit": unit,
                    "standard_planned_qty": sp, "standard_actual_qty": sa, "base_unit": prod["unit"],
                    "etl_warnings": dumps(row_warn) if row_warn else None,
                }
                action = _upsert(conn, "production_plans", ["plan_no", "factory_code", "product_code", "plan_date"], rec_data, is_simulated, batch_id, ts)
                for w in row_warn:
                    warn(f"第 {idx} 行：{w}")
                key_parts = [plan_no, fcode, product_code, plan_date]
            elif dataset_type == "bom":
                product_code = clean_code(rec.get("product_code"))
                material_code = clean_code(rec.get("material_code"))
                if not product_code or not material_code:
                    raise RowError("产品编码与物料编码不能为空")
                if not _master_exists(conn, "products", product_code):
                    raise RowError(f"未知产品编码：{product_code}（请先导入「产品」主数据）")
                mat = _master_exists(conn, "materials", material_code)
                if not mat:
                    raise RowError(f"未知物料编码：{material_code}（请先导入「物料」主数据）")
                qty_per = _parse_required_num(rec, "qty_per", "单位用量", positive=True)
                scrap_raw = parse_number(rec.get("scrap_rate"))
                scrap = 0.0 if scrap_raw is None else scrap_raw
                row_warn = []
                if scrap < 0:
                    raise RowError("损耗率不能为负数")
                if scrap > 1:
                    if scrap <= 100:
                        row_warn.append(f"BOM {product_code}/{material_code} 损耗率 {scrap} 按百分比换算为 {scrap / 100:.4f}")
                        scrap = scrap / 100.0
                    else:
                        raise RowError("损耗率超出合理范围（应为小数或 0-100 百分比）")
                eff_from = parse_date(rec.get("effective_from")) or date(1900, 1, 1)
                eff_to = parse_date(rec.get("effective_to"))
                if eff_to and eff_to < eff_from:
                    raise RowError("失效日期早于生效日期")
                unit = normalize_unit(rec.get("unit")) or mat["unit"]
                std_qty, e1 = convert_quantity(conn, qty_per, unit, mat["unit"])
                if e1:
                    row_warn.append(f"BOM {product_code}/{material_code} 单位无法换算（{unit} → {mat['unit']}）：{e1}，MRP 将标记单位不兼容")
                rec_data = {
                    "product_code": product_code, "material_code": material_code, "qty_per": qty_per,
                    "scrap_rate": scrap, "effective_from": eff_from.isoformat(),
                    "effective_to": eff_to.isoformat() if eff_to else None, "unit": unit,
                    "standard_qty_per": std_qty, "base_unit": mat["unit"],
                    "etl_warnings": dumps(row_warn) if row_warn else None,
                }
                action = _upsert(conn, "bom_lines", ["product_code", "material_code", "effective_from"], rec_data, is_simulated, batch_id, ts)
                for w in row_warn:
                    warn(f"第 {idx} 行：{w}")
                key_parts = [product_code, material_code, eff_from.isoformat()]
            elif dataset_type == "inventory":
                snapshot_date = _parse_required_date(rec, "snapshot_date", "快照日期")
                fcode = clean_code(rec.get("factory_code"))
                wcode = clean_code(rec.get("warehouse_code"))
                item_code = clean_code(rec.get("item_code"))
                if not fcode or not wcode or not item_code:
                    raise RowError("工厂/仓库/物料编码不能为空")
                if not _master_exists(conn, "factories", fcode):
                    raise RowError(f"未知工厂编码：{fcode}（请先导入「工厂」主数据）")
                wh = _master_exists(conn, "warehouses", wcode)
                if not wh:
                    raise RowError(f"未知仓库编码：{wcode}（请先导入「仓库」主数据）")
                if wh["factory_code"] != fcode:
                    raise RowError(f"仓库 {wcode} 不属于工厂 {fcode}")
                item_type = clean_text(rec.get("item_type")).lower() or None
                if item_type in ("产品", "成品"):
                    item_type = "product"
                if item_type in ("物料", "原材料"):
                    item_type = "material"
                item = None
                if item_type == "product":
                    item = _master_exists(conn, "products", item_code)
                    if not item:
                        raise RowError(f"未知产品编码：{item_code}")
                elif item_type == "material":
                    item = _master_exists(conn, "materials", item_code)
                    if not item:
                        raise RowError(f"未知物料编码：{item_code}")
                else:
                    item = _master_exists(conn, "materials", item_code)
                    item_type = "material"
                    if not item:
                        item = _master_exists(conn, "products", item_code)
                        item_type = "product"
                    if not item:
                        raise RowError(f"未知物料/产品编码：{item_code}（请先导入「产品」或「物料」主数据）")
                on_hand = _parse_required_num(rec, "on_hand_qty", "在手数量")
                reserved = parse_number(rec.get("reserved_qty"))
                reserved = 0.0 if reserved is None else reserved
                frozen = parse_number(rec.get("frozen_qty"))
                frozen = 0.0 if frozen is None else frozen
                if reserved < 0 or frozen < 0:
                    raise RowError("预留/冻结数量不能为负数")
                unit = normalize_unit(rec.get("unit")) or item["unit"]
                base = item["unit"]
                soh, e1 = convert_quantity(conn, on_hand, unit, base)
                sres, e2 = convert_quantity(conn, reserved, unit, base)
                sfrz, e3 = convert_quantity(conn, frozen, unit, base)
                row_warn = []
                if e1 or e2 or e3:
                    row_warn.append(f"库存 {wcode}/{item_code} 单位问题：{e1 or e2 or e3}，标准数量为空，相关指标与 MRP 将标记不可计算")
                rec_data = {
                    "snapshot_date": snapshot_date, "factory_code": fcode, "warehouse_code": wcode,
                    "item_type": item_type, "item_code": item_code, "unit": unit,
                    "on_hand_qty": on_hand, "reserved_qty": reserved, "frozen_qty": frozen,
                    "standard_on_hand_qty": soh, "standard_reserved_qty": sres, "standard_frozen_qty": sfrz,
                    "base_unit": base, "etl_warnings": dumps(row_warn) if row_warn else None,
                }
                action = _upsert(conn, "inventory_snapshots", ["snapshot_date", "warehouse_code", "item_code"], rec_data, is_simulated, batch_id, ts)
                for w in row_warn:
                    warn(f"第 {idx} 行：{w}")
                key_parts = [snapshot_date, wcode, item_code]
            elif dataset_type == "purchase_orders":
                po_no = clean_code(rec.get("po_no"))
                line_no = clean_code(rec.get("line_no")) or "1"
                supplier = clean_code(rec.get("supplier_code"))
                fcode = clean_code(rec.get("factory_code"))
                material_code = clean_code(rec.get("material_code"))
                if not po_no or not supplier or not fcode or not material_code:
                    raise RowError("采购单号/供应商/工厂/物料不能为空")
                if not _master_exists(conn, "suppliers", supplier):
                    raise RowError(f"未知供应商编码：{supplier}（请先导入「供应商」主数据）")
                if not _master_exists(conn, "factories", fcode):
                    raise RowError(f"未知工厂编码：{fcode}（请先导入「工厂」主数据）")
                mat = _master_exists(conn, "materials", material_code)
                if not mat:
                    raise RowError(f"未知物料编码：{material_code}（请先导入「物料」主数据）")
                order_date = _parse_required_date(rec, "order_date", "采购下单日期")
                promised = _parse_required_date(rec, "promised_date", "承诺到货日期")
                ordered = _parse_required_num(rec, "ordered_qty", "订购数量", positive=True)
                recv = parse_number(rec.get("qualified_received_qty"))
                recv = 0.0 if recv is None else recv
                rej = parse_number(rec.get("rejected_qty"))
                rej = 0.0 if rej is None else rej
                if recv < 0 or rej < 0:
                    raise RowError("收货/拒收数量不能为负数")
                receipt_date = parse_date(rec.get("receipt_date"))
                status_map = {
                    "open": "open", "confirmed": "confirmed", "closed": "closed", "cancelled": "cancelled", "canceled": "cancelled",
                    "未关闭": "open", "进行中": "open", "已确认": "confirmed", "已关闭": "closed", "关闭": "closed", "取消": "cancelled", "已取消": "cancelled",
                }
                raw_status = clean_text(rec.get("status")).lower()
                if raw_status:
                    status = status_map.get(raw_status, "open")
                    if raw_status not in status_map:
                        warn(f"第 {idx} 行：未识别采购状态 {raw_status!r}，按 open 处理")
                else:
                    status = "closed" if recv >= ordered and receipt_date else "open"
                unit = normalize_unit(rec.get("unit")) or mat["unit"]
                so, e1 = convert_quantity(conn, ordered, unit, mat["unit"])
                sr, e2 = convert_quantity(conn, recv, unit, mat["unit"])
                sj, e3 = convert_quantity(conn, rej, unit, mat["unit"])
                row_warn = []
                if e1 or e2 or e3:
                    row_warn.append(f"采购 {po_no}/{line_no} 单位问题：{e1 or e2 or e3}，标准数量为空，采购与 MRP 将标记不可计算")
                rec_data = {
                    "po_no": po_no, "line_no": line_no, "supplier_code": supplier, "factory_code": fcode,
                    "material_code": material_code, "order_date": order_date, "promised_date": promised,
                    "ordered_qty": ordered, "qualified_received_qty": recv, "rejected_qty": rej,
                    "receipt_date": receipt_date.isoformat() if receipt_date else None, "status": status,
                    "unit": unit, "standard_ordered_qty": so, "standard_received_qty": sr,
                    "standard_rejected_qty": sj, "base_unit": mat["unit"],
                    "etl_warnings": dumps(row_warn) if row_warn else None,
                }
                action = _upsert(conn, "purchase_orders", ["po_no", "line_no"], rec_data, is_simulated, batch_id, ts)
                for w in row_warn:
                    warn(f"第 {idx} 行：{w}")
                key_parts = [po_no, line_no]
            elif dataset_type == "external_indicators":
                code = clean_code(rec.get("indicator_code"))
                name = clean_text(rec.get("indicator_name"))
                if not code or not name:
                    raise RowError("指标编码与名称不能为空")
                obs = _parse_required_date(rec, "observation_date", "观测日期")
                value = parse_number(rec.get("value"))
                if value is None:
                    raise RowError("指标数值缺失或不是数字")
                source_code = clean_code(rec.get("source_code")) or "imported"
                source_name = clean_text(rec.get("source_name")) or "用户导入外部指标"
                source_url = clean_text(rec.get("source_url")) or None
                conn.execute(
                    """INSERT INTO external_points(source_code, indicator_code, indicator_name, observation_date, value, unit, source_name, source_url, fetched_at)
                    VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(source_code, indicator_code, observation_date) DO UPDATE SET
                    indicator_name=excluded.indicator_name, value=excluded.value, unit=excluded.unit,
                    source_name=excluded.source_name, source_url=excluded.source_url, fetched_at=excluded.fetched_at""",
                    (source_code, code, name, obs, value, clean_text(rec.get("unit")) or None, source_name, source_url, ts),
                )
                action = "updated"
                key_parts = [source_code, code, obs]
            else:
                raise RowError(f"未知数据集：{dataset_type}")

            if action == "inserted":
                inserted += 1
            elif action == "updated":
                updated += 1
        except RowError as exc:
            skipped += 1
            errors.append(f"第 {idx} 行：{exc}")
        except Exception as exc:  # noqa: BLE001
            skipped += 1
            errors.append(f"第 {idx} 行：{type(exc).__name__} {exc}")

    result = {
        "batch_id": batch_id,
        "dataset_type": dataset_type,
        "total_rows": len(rows),
        "inserted_rows": inserted,
        "updated_rows": updated,
        "skipped_rows": skipped,
        "duplicate_rows": duplicates,
        "warning_count": len(warnings),
        "error_count": len(errors),
        "warnings": warnings[:100],
        "errors": errors[:100],
        "result_ref": f"import_batch:{batch_id}",
    }
    ts_end = now_iso()
    conn.execute(
        """UPDATE import_batches SET status='success', total_rows=?, inserted_rows=?, updated_rows=?, skipped_rows=?,
           duplicate_rows=?, warning_count=?, error_count=?, warnings_json=?, errors_json=?, completed_at=? WHERE id=?""",
        (len(rows), inserted, updated, skipped, duplicates, len(warnings), len(errors), dumps(warnings), dumps(errors), ts_end, batch_id),
    )
    conn.execute(
        """UPDATE data_sources SET last_run_at=?, last_result=?, last_error=NULL, status='ready', updated_at=? WHERE code='file_upload'""",
        (ts_end, f"数据集 {dataset_type}：新增 {inserted}，更新 {updated}，跳过 {skipped}", ts_end),
    )
    # 仅当确实写入了手动上传的「业务事实数据」时才切换到「手动上传数据」环境：
    # 1) 全部行报错（如主数据尚未导入）时不再把用户切到空环境；
    # 2) 只导入主数据（工厂/仓库/产品/物料/供应商/客户）时保持原环境，等业务数据导入后再切换。
    FACT_DATASETS = {"sales_orders", "production_plans", "bom", "inventory", "purchase_orders"}
    if not is_simulated and dataset_type in FACT_DATASETS and (inserted + updated) > 0:
        data_env.set_mode(data_env.MODE_MANUAL, conn)
    log_fn(f"导入完成：总行数 {len(rows)}，新增 {inserted}，更新 {updated}，跳过 {skipped}，警告 {len(warnings)}，错误 {len(errors)}")
    return result


def _upsert(conn, table: str, conflict_cols, data: dict, is_simulated: int, batch_id: int, ts: str) -> str:
    cols = list(data.keys())
    if table not in ("factories", "warehouses", "products", "materials", "suppliers", "customers", "sales_orders", "production_plans", "bom_lines", "inventory_snapshots", "purchase_orders", "external_points"):
        raise RuntimeError("invalid table")
    conflict = conflict_cols if isinstance(conflict_cols, (list, tuple)) else [conflict_cols]
    env_scoped = table in ("sales_orders", "production_plans", "bom_lines", "inventory_snapshots", "purchase_orders")
    target = conflict + (["is_simulated"] if env_scoped else [])
    where = " AND ".join(f"{c}=?" for c in target)
    where_vals = tuple(data[c] for c in conflict) + ((is_simulated,) if env_scoped else ())
    existing = conn.execute(f"SELECT 1 FROM {table} WHERE {where}", where_vals).fetchone()
    all_cols = cols + ["is_simulated", "batch_id", "updated_at"]
    values = [data[c] for c in cols] + [is_simulated, batch_id, ts]
    placeholders = ", ".join("?" for _ in all_cols)
    if existing:
        update_cols = [c for c in cols if c != "is_simulated"] + ["batch_id", "updated_at"]
        set_clause = ", ".join(f"{c}=excluded.{c}" for c in update_cols)
        sql = f"INSERT INTO {table}({', '.join(all_cols)}) VALUES({placeholders}) ON CONFLICT({', '.join(target)}) DO UPDATE SET {set_clause}"
        conn.execute(sql, values)
        return "updated"
    else:
        extra_cols = []
        extra_vals = []
        if env_scoped:
            extra_cols = ["created_at"]
            extra_vals = [ts]
        sql = f"INSERT INTO {table}({', '.join(all_cols + extra_cols)}) VALUES({', '.join('?' for _ in all_cols + extra_cols)})"
        conn.execute(sql, values + extra_vals)
        return "inserted"


def _raw_business_key(dataset_type: str, rec: dict) -> list[str] | None:
    def code(k):
        return clean_code(rec.get(k))
    if dataset_type in ("factories", "warehouses", "products", "materials", "suppliers", "customers"):
        v = code("code")
        return [v] if v else None
    if dataset_type == "sales_orders":
        a, b = code("order_no"), code("line_no") or "1"
        return [a, b] if a else None
    if dataset_type == "production_plans":
        a, b, c = code("plan_no"), code("factory_code"), code("product_code")
        d = parse_date(rec.get("plan_date"))
        return [a, b, c, d.isoformat()] if a and b and c and d else None
    if dataset_type == "bom":
        a, b = code("product_code"), code("material_code")
        d = parse_date(rec.get("effective_from")) or date(1900, 1, 1)
        return [a, b, d.isoformat()] if a and b else None
    if dataset_type == "inventory":
        a, b, c = parse_date(rec.get("snapshot_date")), code("warehouse_code"), code("item_code")
        return [a.isoformat(), b, c] if a and b and c else None
    if dataset_type == "purchase_orders":
        a, b = code("po_no"), code("line_no") or "1"
        return [a, b] if a else None
    if dataset_type == "external_indicators":
        a = code("source_code") or "imported"
        b = code("indicator_code")
        d = parse_date(rec.get("observation_date"))
        return [a, b, d.isoformat()] if b and d else None
    return None
