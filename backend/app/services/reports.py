"""Automated report generation (XLSX) for daily / weekly / monthly reports."""
from __future__ import annotations

import calendar
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .. import config, db
from ..util import dumps, loads, now_iso, parse_date, today, week_start
from .alerts import compute_alerts
from .analytics import (
    inventory_analysis,
    is_simulated_data,
    orders_analysis,
    parse_filters,
    production_analysis,
    purchase_analysis,
    supplier_analysis,
)
from .mrp import compute_mrp
from . import data_env

REPORT_TYPES = {"daily": "日报", "weekly": "周报", "monthly": "月报"}

HEADER_FILL = PatternFill("solid", fgColor="1F4E79")
HEADER_FONT = Font(bold=True, color="FFFFFF")
SECTION_FILL = PatternFill("solid", fgColor="DDEBF7")
WARN_FILL = PatternFill("solid", fgColor="FFF2CC")
THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def period_for(report_type: str, anchor: date | None = None) -> tuple[date, date, str]:
    anchor = anchor or today()
    if report_type == "daily":
        return anchor, anchor, anchor.isoformat()
    if report_type == "weekly":
        s = week_start(anchor)
        e = s + timedelta(days=6)
        iso = s.isocalendar()
        return s, e, f"{iso.year}-W{iso.week:02d}（{s.isoformat()} ~ {e.isoformat()}）"
    if report_type == "monthly":
        s = anchor.replace(day=1)
        last = calendar.monthrange(anchor.year, anchor.month)[1]
        e = anchor.replace(day=last)
        return s, e, f"{anchor.year}-{anchor.month:02d}"
    raise ValueError("报表类型仅支持 daily / weekly / monthly")


def fmt_agg(agg: dict | None) -> str:
    if not agg:
        return "N/A"
    if agg.get("value") is not None:
        return f"{agg['value']} {agg.get('unit') or ''}".strip()
    groups = agg.get("groups") or []
    if groups:
        return "；".join(f"{g['value']} {g['unit']}" for g in groups)
    reason = agg.get("unavailable_reason")
    return f"N/A（{reason}）" if reason else "N/A"


def fmt_rate(v) -> str:
    if v is None:
        return "N/A"
    return f"{v * 100:.1f}%"


def fmt_num(v) -> str:
    if v is None:
        return "N/A"
    return str(v)


def _autosize(ws, min_w=10, max_w=45):
    for col in ws.columns:
        letter = get_column_letter(col[0].column)
        width = min_w
        for c in col:
            val = "" if c.value is None else str(c.value)
            # CJK chars roughly double width
            w = sum(2 if ord(ch) > 127 else 1 for ch in val)
            width = max(width, min(max_w, w + 2))
        ws.column_dimensions[letter].width = width


def _title(ws, row: int, text: str, width: int = 8):
    ws.cell(row=row, column=1, value=text).font = Font(bold=True, size=13, color="1F4E79")
    return row + 1


def _section(ws, row: int, text: str, width: int = 8):
    cell = ws.cell(row=row, column=1, value=text)
    cell.font = Font(bold=True, size=11)
    cell.fill = SECTION_FILL
    for c in range(2, width + 1):
        ws.cell(row=row, column=c).fill = SECTION_FILL
    return row + 1


def _table(ws, row: int, headers: list[str], rows: list[list], max_width: int = 45):
    for j, h in enumerate(headers, 1):
        c = ws.cell(row=row, column=j, value=h)
        c.font = HEADER_FONT
        c.fill = HEADER_FILL
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = BORDER
    row += 1
    if not rows:
        ws.cell(row=row, column=1, value="无数据").border = BORDER
        return row + 2
    for data in rows:
        for j, v in enumerate(data, 1):
            if isinstance(v, (dict, list)):
                v = dumps(v)
            c = ws.cell(row=row, column=j, value=v)
            c.border = BORDER
            c.alignment = Alignment(vertical="top", wrap_text=isinstance(v, str) and len(v) > 30)
        row += 1
    return row + 1


def _kv(ws, row: int, pairs: list[tuple[str, object]], max_width: int = 8):
    for k, v in pairs:
        ws.cell(row=row, column=1, value=k).font = Font(bold=True)
        ws.cell(row=row, column=2, value=v)
        row += 1
    return row + 1


def build_report_data(conn, report_type: str, start: date, end: date, filters: dict | None) -> dict:
    raw_filters = dict(filters or {})
    raw_filters["date_from"] = start.isoformat()
    raw_filters["date_to"] = end.isoformat()
    raw_filters["as_of"] = end.isoformat()
    f = parse_filters(raw_filters)
    orders = orders_analysis(f, conn=conn)
    production = production_analysis(f, conn=conn)
    inventory = inventory_analysis(f, conn=conn)
    purchase = purchase_analysis(f, conn=conn)
    supplier = supplier_analysis(f, conn=conn)
    mrp_filters = {"factory": f.get("factory"), "material": f.get("material")}
    mrp = compute_mrp(conn, as_of=end.isoformat(), horizon_weeks=8, factory=f.get("factory"), material=f.get("material"))
    alerts = compute_alerts(conn, as_of=end.isoformat(), mrp_result=mrp, persist=False)
    external = [dict(r) for r in conn.execute("SELECT * FROM external_points ORDER BY indicator_code, observation_date DESC").fetchall()]
    return {
        "report_type": report_type,
        "report_label": REPORT_TYPES.get(report_type, report_type),
        "period_start": start.isoformat(),
        "period_end": end.isoformat(),
        "filters": f,
        "orders": orders,
        "production": production,
        "inventory": inventory,
        "purchase": purchase,
        "supplier": supplier,
        "mrp": mrp,
        "alerts": alerts,
        "external": external,
        "is_simulated": is_simulated_data(conn),
        "data_updated_at": orders["meta"].get("data_updated_at"),
        "generated_at": now_iso(),
    }


def build_summary_text(data: dict) -> list[str]:
    o = data["orders"]["kpis"]
    p = data["production"]["kpis"]
    inv = data["inventory"]["kpis"]
    pur = data["purchase"]["kpis"]
    mrp = data["mrp"]["summary"]
    al = data["alerts"]
    lines = [
        f"订单履约：订单行 {o['order_lines']}，履约率 {fmt_rate(o['fulfillment_rate']['value'])}，准时率 {fmt_rate(o['on_time_rate']['value'])}，逾期行 {o['overdue_lines']}。",
        f"生产达成：计划行 {p['plan_rows']}，达成率 {fmt_rate(p['achievement_rate']['value'])}，缺失实际产量 {p['missing_actual_rows']} 行。",
        f"库存健康：可用库存 {fmt_agg(inv['available_qty'])}，低库存物料 {inv['low_stock_count']} 项，平均覆盖天数 {fmt_num(inv['avg_coverage_days'])}。",
        f"采购执行：采购行 {pur['po_lines']}，到货率 {fmt_rate(pur['received_rate']['value'])}，准时率 {fmt_rate(pur['on_time_rate']['value'])}，未关闭逾期 {pur['open_overdue_lines']} 行。",
        f"MRP 计划（未来 {mrp['horizon_weeks']} 周）：短缺物料 {mrp['shortage_material_count']} 项，首次短缺 {mrp['first_shortage_date'] or '无'}，需加急行 {mrp['expedite_row_count']}。",
        f"异常预警：共 {al['total']} 条（库存低位 {al['counts_by_type'].get('low_stock', 0)}，MRP 短缺 {al['counts_by_type'].get('mrp_shortage', 0)}，采购延迟 {al['counts_by_type'].get('purchase_delay', 0)}，订单逾期 {al['counts_by_type'].get('order_overdue', 0)}）。",
    ]
    return lines


def create_workbook(data: dict) -> Workbook:
    wb = Workbook()
    ws = wb.active
    ws.title = "报告摘要"
    title = f"供应链运营{data['report_label']}报告"
    r = 1
    ws.cell(row=r, column=1, value=title).font = Font(bold=True, size=16, color="1F4E79")
    r += 2
    r = _kv(ws, r, [
        ("统计周期", f"{data['period_start']} ~ {data['period_end']}"),
        ("生成时间", data["generated_at"]),
        ("数据更新时间", data["data_updated_at"] or "N/A"),
        ("筛选项", f"工厂={data['filters'].get('factory') or '全部'}，仓库={data['filters'].get('warehouse') or '全部'}，产品={data['filters'].get('product') or '全部'}，物料={data['filters'].get('material') or '全部'}，客户={data['filters'].get('customer') or '全部'}，供应商={data['filters'].get('supplier') or '全部'}"),
        ("数据口径", "订单/生产/采购按统计周期内业务日期过滤；库存取 as_of 日期前最新快照；MRP 以 as_of 所在周起滚动 8 周；不同计量单位不可换算时按单位分组展示，不直接汇总；缺失值显示 N/A。"),
    ])
    if data.get("is_simulated"):
        c = ws.cell(row=r, column=1, value="提示：当前数据包含模拟演示数据，仅用于流程验证，不代表真实企业运营结果。")
        c.font = Font(bold=True, color="9C5700")
        c.fill = WARN_FILL
        r += 2
    r = _section(ws, r, "核心摘要")
    for line in build_summary_text(data):
        ws.cell(row=r, column=1, value=line)
        r += 1
    r += 1
    r = _section(ws, r, "核心指标")
    o = data["orders"]["kpis"]; p = data["production"]["kpis"]; inv = data["inventory"]["kpis"]; pur = data["purchase"]["kpis"]; mrp = data["mrp"]["summary"]
    rows = [
        ["订单履约率", fmt_rate(o["fulfillment_rate"]["value"]), "交付数量/订单数量"],
        ["订单准时率", fmt_rate(o["on_time_rate"]["value"]), "仅统计已完成且可判断交付日期的行"],
        ["逾期订单行", o["overdue_lines"], "要求交付日早于 as_of 且仍有未交数量"],
        ["生产计划达成率", fmt_rate(p["achievement_rate"]["value"]), "实际合格产量/计划产量，仅 confirmed/approved"],
        ["库存可用数量", fmt_agg(inv["available_qty"]), "在库-预留-冻结，最新快照"],
        ["低库存物料数", inv["low_stock_count"], "可用库存低于安全库存"],
        ["平均库存覆盖天数", fmt_num(inv["avg_coverage_days"]), "当前可用库存/窗口内日均耗用"],
        ["采购到货率", fmt_rate(pur["received_rate"]["value"]), "合格收货量/订购量"],
        ["采购准时率", fmt_rate(pur["on_time_rate"]["value"]), "仅统计已完成且可判断的采购行"],
        ["未关闭逾期采购行", pur["open_overdue_lines"], "未完成且已过承诺到货日"],
        ["MRP 短缺物料数", mrp["shortage_material_count"], f"未来 {mrp['horizon_weeks']} 周净需求>0 的工厂+物料"],
        ["MRP 短缺总量", fmt_agg(mrp["total_shortage"]), "按单位分组展示"],
        ["MRP 需加急行", mrp["expedite_row_count"], "建议下单日期早于 as_of"],
        ["异常预警总数", data["alerts"]["total"], "截至 as_of 计算"],
    ]
    r = _table(ws, r, ["指标", "数值", "口径说明"], rows)
    ws.cell(row=r, column=1, value="注：所有比率、数量缺失时显示 N/A 并标注原因；数量涉及不同单位无法换算时按单位分组展示。")
    _autosize(ws, 12, 90)

    # Orders sheet
    ws = wb.create_sheet("订单履约")
    r = 1
    r = _title(ws, r, "订单履约分析")
    r = _table(ws, r, ["指标", "数值"], [
        ["订单数量", fmt_agg(o["ordered_qty"])], ["交付数量", fmt_agg(o["delivered_qty"])],
        ["未交数量", fmt_agg(o["open_qty"])], ["履约率", fmt_rate(o["fulfillment_rate"]["value"])],
        ["准时率", fmt_rate(o["on_time_rate"]["value"])], ["逾期订单行", o["overdue_lines"]],
        ["逾期数量", fmt_agg(o["overdue_qty"])], ["可判断准时行", o["judgeable_lines"]],
        ["不可判断行", o["not_judgeable_lines"]], ["状态分布", "；".join(f"{k}:{v}" for k, v in data["orders"]["status_breakdown"].items())],
    ])
    for w in data["orders"].get("warnings", []):
        ws.cell(row=r, column=1, value="警告：" + w).fill = WARN_FILL
        r += 1
    r += 1
    r = _section(ws, r, "按客户汇总")
    r = _table(ws, r, ["客户编码", "客户", "订单行", "逾期行", "订购数量", "交付数量", "履约率"], [
        [c["customer_code"], c["customer_name"], c["order_lines"], c["overdue_lines"],
         fmt_agg({"value": c["ordered"], "unit": c["ordered_groups"][0]["unit"] if len(c["ordered_groups"]) == 1 else None, "groups": c["ordered_groups"], "unavailable_reason": None if c["ordered"] is not None else "多单位/缺失"}),
         fmt_agg({"value": c["delivered"], "unit": c["delivered_groups"][0]["unit"] if len(c["delivered_groups"]) == 1 else None, "groups": c["delivered_groups"], "unavailable_reason": None if c["delivered"] is not None else "多单位/缺失"}),
         fmt_rate(c["fulfillment_rate"])] for c in data["orders"]["by_customer"]
    ])
    r = _section(ws, r, "趋势")
    r = _table(ws, r, ["时间", "订单行", "订购数量", "交付数量", "履约率", "逾期行"], [
        [t["bucket"], t.get("order_lines", 0), fmt_agg({"value": t["order_qty"], "unit": None, "groups": t.get("order_qty_groups", []), "unavailable_reason": None}),
         fmt_agg({"value": t["delivered_qty"], "unit": None, "groups": t.get("delivered_qty_groups", []), "unavailable_reason": None}),
         fmt_rate(t["fulfillment_rate"]), t.get("overdue_lines", 0)]
        for t in data["orders"]["trend"]
    ])
    r = _section(ws, r, "订单明细")
    r = _table(ws, r, ["订单号", "行号", "客户", "产品", "订单日期", "要求交付日", "实际交付日", "订购数量", "交付数量", "未交数量", "单位", "状态", "是否逾期", "逾期天数"], [
        [d["order_no"], d["line_no"], d.get("customer_name"), d.get("product_name"), d["order_date"], d["required_date"],
         d.get("delivery_date"), d.get("ordered_qty"), d.get("delivered_qty"), d.get("open_qty"), d.get("unit") or d.get("base_unit"),
         d["status"], "是" if d.get("is_overdue") else "否", d.get("late_days")]
        for d in data["orders"]["details"]
    ])
    _autosize(ws)

    # Production sheet
    ws = wb.create_sheet("生产达成")
    r = 1
    r = _title(ws, r, "生产达成分析")
    r = _table(ws, r, ["指标", "数值"], [
        ["计划产量", fmt_agg(p["planned_qty"])], ["实际产量", fmt_agg(p["actual_qty"])],
        ["达成率", fmt_rate(p["achievement_rate"]["value"])], ["计划行数", p["plan_rows"]],
        ["缺失实际产量行", p["missing_actual_rows"]], ["被排除草稿/取消行", p["excluded_rows"]],
    ])
    for w in data["production"].get("warnings", []):
        ws.cell(row=r, column=1, value="警告：" + w).fill = WARN_FILL
        r += 1
    r += 1
    r = _section(ws, r, "按工厂")
    r = _table(ws, r, ["工厂", "计划行", "计划产量", "实际产量", "达成率", "缺实际产量行"], [
        [f"{x['factory_code']} {x.get('factory_name') or ''}", x["plan_rows"], fmt_agg({"value": x["planned_qty"], "unit": None, "groups": x["planned_groups"], "unavailable_reason": None}),
         fmt_agg({"value": x["actual_qty"], "unit": None, "groups": x["actual_groups"], "unavailable_reason": None}),
         fmt_rate(x["achievement_rate"]), x["missing_actual"]] for x in data["production"]["by_factory"]
    ])
    r = _section(ws, r, "按产品")
    r = _table(ws, r, ["产品", "计划行", "计划产量", "实际产量", "达成率", "缺实际产量行"], [
        [f"{x['product_code']} {x.get('product_name') or ''}", x["plan_rows"], fmt_agg({"value": x["planned_qty"], "unit": None, "groups": x["planned_groups"], "unavailable_reason": None}),
         fmt_agg({"value": x["actual_qty"], "unit": None, "groups": x["actual_groups"], "unavailable_reason": None}),
         fmt_rate(x["achievement_rate"]), x["missing_actual"]] for x in data["production"]["by_product"]
    ])
    r = _section(ws, r, "趋势")
    r = _table(ws, r, ["时间", "计划数量", "实际产量", "达成率", "缺实际产量"], [
        [t["bucket"], fmt_agg({"value": t["planned_qty"], "unit": None, "groups": t["planned_groups"], "unavailable_reason": None}),
         fmt_agg({"value": t["actual_qty"], "unit": None, "groups": t["actual_groups"], "unavailable_reason": None}),
         fmt_rate(t["achievement_rate"]), t["missing_actual"]] for t in data["production"]["trend"]
    ])
    r = _section(ws, r, "计划明细")
    r = _table(ws, r, ["计划号", "工厂", "产品", "计划日期", "计划数量", "实际产量", "单位", "状态"], [
        [d["plan_no"], d["factory_code"], d["product_code"], d["plan_date"], d.get("planned_qty"), d.get("actual_qty"), d.get("unit") or d.get("base_unit"), d["status"]]
        for d in data["production"]["details"]
    ])
    _autosize(ws)

    # Inventory + MRP
    ws = wb.create_sheet("库存与MRP")
    r = 1
    r = _title(ws, r, "库存健康与 MRP 计划")
    r = _table(ws, r, ["指标", "数值"], [
        ["在库数量", fmt_agg(inv["on_hand_qty"])], ["可用数量", fmt_agg(inv["available_qty"])],
        ["预留数量", fmt_agg(inv["reserved_qty"])], ["冻结数量", fmt_agg(inv["frozen_qty"])],
        ["低库存物料", inv["low_stock_count"]], ["平均覆盖天数", fmt_num(inv["avg_coverage_days"])],
        ["统计期库存周转", fmt_agg(inv["turnover"])], ["库存快照日期", inv.get("snapshot_date") or "N/A"],
    ])
    for w in data["inventory"].get("warnings", []):
        ws.cell(row=r, column=1, value="警告：" + w).fill = WARN_FILL
        r += 1
    r += 1
    r = _section(ws, r, "低库存明细（低于安全库存）")
    r = _table(ws, r, ["工厂", "仓库", "物料/产品", "名称", "单位", "可用数量", "安全库存", "缺口", "快照日期"], [
        [x["factory_code"], x["warehouse_code"], x["item_code"], x["item_name"], x["unit"], x["available_qty"], x["safety_stock"], x["gap"], x["snapshot_date"]]
        for x in data["inventory"]["low_stock"]
    ])
    r = _section(ws, r, "库存明细")
    r = _table(ws, r, ["工厂", "类型", "编码", "名称", "单位", "在库", "预留", "冻结", "可用", "安全库存", "低于安全库存", "覆盖天数", "周转率", "说明"], [
        [x["factory_code"], x["item_type"], x["item_code"], x["item_name"], x["unit"], x["on_hand_qty"], x["reserved_qty"], x["frozen_qty"],
         x["available_qty"], x["safety_stock"], "是" if x["below_safety"] else ("否" if x["below_safety"] is False else "不适用"),
         x["coverage_days"], x["turnover"], x.get("coverage_reason") or x.get("turnover_reason") or ""]
        for x in data["inventory"]["items"]
    ])
    r = _section(ws, r, f"MRP 摘要（{mrp['window_start']} ~ {mrp['window_end']}，{mrp['horizon_weeks']} 周）")
    r = _table(ws, r, ["指标", "数值"], [
        ["短缺物料数", mrp["shortage_material_count"]], ["短缺行数", mrp["shortage_row_count"]],
        ["短缺数量", fmt_agg(mrp["total_shortage"])], ["建议补货数量", fmt_agg(mrp["total_planned_receipt"])],
        ["首次短缺日期", mrp["first_shortage_date"] or "无"], ["需加急行", mrp["expedite_row_count"]],
        ["缺失参数行", mrp["missing_parameter_row_count"]], ["BOM 缺失问题数", mrp["bom_missing_count"]],
        ["单位无法换算问题数", mrp["unit_incompatible_count"]],
    ])
    r = _section(ws, r, "MRP 问题清单")
    r = _table(ws, r, ["类型", "级别", "工厂", "产品", "物料", "计划号", "说明"], [
        [i["type"], i.get("severity"), i.get("factory_code"), i.get("product_code"), i.get("material_code"), i.get("plan_no"), i["message"]]
        for i in data["mrp"]["issues"]
    ])
    r = _section(ws, r, "MRP 物料汇总")
    r = _table(ws, r, ["工厂", "物料", "名称", "单位", "建议补货合计", "短缺合计", "首次短缺日期", "缺安全库存", "缺提前期"], [
        [x["factory_code"], x["material_code"], x["material_name"], x["unit"], x["total_planned_receipt"], x["total_shortage"],
         x["first_shortage_date"] or "", "是" if x["safety_stock_missing"] else "否", "是" if x["lead_time_missing"] else "否"]
        for x in mrp["by_material"]
    ])
    r = _section(ws, r, "MRP 短缺/计划行明细")
    r = _table(ws, r, ["工厂", "物料", "名称", "单位", "周开始", "周结束", "毛需求", "期初库存", "在途到货", "安全库存", "净需求", "建议补货", "期末预计", "建议下单日", "下单状态", "标记", "需求来源"], [
        [x["factory_code"], x["material_code"], x["material_name"], x["unit"], x["week_start"], x["week_end"],
         x["gross_demand"], x["opening_inventory"], x["arrivals"], x["safety_stock"], x["net_demand"], x["planned_receipt"],
         x["ending_inventory"], x["suggested_order_date"] or "N/A", x["suggested_order_status"], "、".join(x["flags"]),
         "；".join(f"{s['plan_no']}({s['product_code']}×{s['planned_qty']})" for s in x["demand_sources"])]
        for x in data["mrp"]["rows"]
    ])
    _autosize(ws)

    # Purchase & supplier
    ws = wb.create_sheet("采购与供应商")
    r = 1
    r = _title(ws, r, "采购执行与供应商绩效")
    r = _table(ws, r, ["指标", "数值"], [
        ["采购行数", pur["po_lines"]], ["订购数量", fmt_agg(pur["ordered_qty"])],
        ["合格收货数量", fmt_agg(pur["received_qty"])], ["未交数量", fmt_agg(pur["outstanding_qty"])],
        ["到货率", fmt_rate(pur["received_rate"]["value"])], ["准时率", fmt_rate(pur["on_time_rate"]["value"])],
        ["平均延迟天数", fmt_num(pur["avg_delay_days"])], ["已完成行", pur["completed_lines"]],
        ["可判断准时行", pur["judgeable_lines"]], ["延期完成行", pur["late_completed_lines"]],
        ["未关闭逾期行", pur["open_overdue_lines"]], ["已排除取消行", pur["cancelled_lines"]],
    ])
    for w in data["purchase"].get("warnings", []):
        ws.cell(row=r, column=1, value="警告：" + w).fill = WARN_FILL
        r += 1
    r += 1
    r = _section(ws, r, "供应商绩效")
    r = _table(ws, r, ["供应商编码", "供应商", "采购行", "已完成", "可判断", "准时行", "准时率", "平均延迟天数", "延期完成行", "未关闭逾期行", "合格率", "无拒收行占比"], [
        [x["supplier_code"], x["supplier_name"], x["po_lines"], x["completed_lines"], x["judgeable_lines"], x["on_time_lines"],
         fmt_rate(x["on_time_rate"]), fmt_num(x["avg_delay_days"]), x["late_lines"], x["open_overdue_lines"],
         fmt_agg(x["qualified_rate"]), fmt_rate(x["qualified_line_rate"])]
        for x in data["supplier"]["suppliers"]
    ])
    r = _section(ws, r, "按物料未交数量")
    r = _table(ws, r, ["物料编码", "物料", "单位", "未交数量", "采购行", "未关闭逾期行"], [
        [x["material_code"], x["material_name"], x["unit"], fmt_agg({"value": x["outstanding_qty"], "unit": x["unit"] if x["outstanding_qty"] is not None else None, "groups": x["outstanding_groups"], "unavailable_reason": None}),
         x["po_lines"], x["open_overdue_lines"]] for x in data["purchase"]["by_material"]
    ])
    r = _section(ws, r, "采购明细")
    r = _table(ws, r, ["采购单号", "行号", "供应商", "工厂", "物料", "下单日期", "承诺到货日", "订购数量", "合格收货", "拒收数量", "收货日期", "单位", "状态", "完成状态", "未交数量", "是否逾期", "延迟天数"], [
        [d["po_no"], d["line_no"], d.get("supplier_name"), d["factory_code"], d["material_code"], d["order_date"], d["promised_date"],
         d.get("ordered_qty"), d.get("received_qty"), d.get("rejected_qty"), d.get("receipt_date"), d.get("unit") or d.get("base_unit"),
         d["status"], d.get("completion_state"), d.get("outstanding_qty"), "是" if (d.get("is_open_overdue") or d.get("is_late_completed")) else "否", d.get("delay_days")]
        for d in data["purchase"]["details"]
    ])
    _autosize(ws)

    # Alerts
    ws = wb.create_sheet("异常预警")
    r = 1
    r = _title(ws, r, f"异常预警清单（as_of={data['alerts']['as_of']}）")
    r = _table(ws, r, ["类型", "级别", "状态", "标题", "说明", "首次发现", "最近识别"], [
        [{"low_stock": "库存低位", "mrp_shortage": "MRP 短缺", "purchase_delay": "采购延迟", "order_overdue": "订单逾期"}.get(a["alert_type"], a["alert_type"]),
         a["severity"], a["status"], a["title"], a["description"], a.get("first_detected_at"), a.get("last_detected_at")]
        for a in data["alerts"]["alerts"]
    ])
    _autosize(ws)

    # External indicators
    ws = wb.create_sheet("外部行业指标")
    r = 1
    r = _title(ws, r, "公开行业指标（世界银行等外部来源）")
    ws.cell(row=r, column=1, value="说明：外部公开指标仅作行业背景参考，不与企业内部运营数据混合计算。")
    r += 2
    r = _table(ws, r, ["来源", "指标编码", "指标名称", "统计期", "数值", "单位", "来源链接", "抓取时间"], [
        [x.get("source_code"), x.get("indicator_code"), x.get("indicator_name"), x.get("observation_date"), x.get("value"), x.get("unit"), x.get("source_url"), x.get("fetched_at")]
        for x in data["external"]
    ])
    _autosize(ws)

    # Data notes sheet
    ws = wb.create_sheet("口径与数据质量")
    r = 1
    r = _title(ws, r, "口径与数据质量说明")
    notes = [
        "1. 报告依据平台已接入数据自动生成；不替代 ERP / MES / WMS / SRM 系统中的法定或官方台账。",
        "2. 数量指标按标准单位换算后计算；不同计量单位之间无明确换算关系时按单位分组展示，不直接汇总；缺失值显示 N/A 并说明原因。",
        "3. 订单准时率仅对已完成且有交付日期的行计算分母；生产达成率仅对 confirmed/approved 计划且有实际产量的行计算；采购准时率仅对已完成且可判断的行计算。",
        "4. MRP 为单层 BOM 展开、按周滚动计算，含安全库存、共享仓库可用库存与在途扣减；建议补货仅作计划参考，不自动创建采购订单。",
        "5. 非共享仓库库存不并入工厂 MRP 共享池，但可在库存明细中查看。",
        "6. 外部行业指标与世界银行公开数据源存在网络/频率限制，抓取失败时保留上次数据并标注。",
    ]
    for n in notes:
        ws.cell(row=r, column=1, value=n)
        r += 1
    _autosize(ws, 20, 120)
    return wb


def run_report_generation(conn, report_id: int) -> dict:
    row = conn.execute("SELECT * FROM reports WHERE id=?", (report_id,)).fetchone()
    if not row:
        raise ValueError("报表记录不存在")
    row = dict(row)
    if row["status"] == "success" and row["file_path"] and Path(row["file_path"]).exists():
        return loads(row.get("summary_json"), {}) or {"report_id": report_id, "reused": True}
    conn.execute("UPDATE reports SET status='generating', error=NULL, updated_at=? WHERE id=?", (now_iso(), report_id))
    conn.commit()
    try:
        start = parse_date(row["period_start"])
        end = parse_date(row["period_end"])
        filters = loads(row.get("filters_json"), {})
        data = build_report_data(conn, row["report_type"], start, end, filters)
        wb = create_workbook(data)
        out_dir = config.reports_dir()
        out_dir.mkdir(parents=True, exist_ok=True)
        safe_period = f"{row['period_start']}_{row['period_end']}"
        file_name = row.get("file_name") or f"供应链运营{REPORT_TYPES.get(row['report_type'], row['report_type'])}报告_{safe_period}_{report_id}.xlsx"
        path = out_dir / file_name
        wb.save(path)
        size = path.stat().st_size
        summary = {
            "summary_lines": build_summary_text(data),
            "is_simulated": data["is_simulated"],
            "data_updated_at": data.get("data_updated_at"),
            "alerts_total": data["alerts"]["total"],
            "mrp_shortage_materials": data["mrp"]["summary"]["shortage_material_count"],
            "orders_kpis": data["orders"]["kpis"],
            "generated_at": data["generated_at"],
        }
        title = f"供应链运营{REPORT_TYPES.get(row['report_type'], row['report_type'])}报告（{row.get('period_label') or safe_period}）"
        conn.execute(
            """UPDATE reports SET status='success', title=?, file_path=?, file_name=?, file_size=?,
               summary_json=?, data_updated_at=?, has_simulated=?, error=NULL, updated_at=? WHERE id=?""",
            (
                title, str(path), file_name, size, dumps(summary), data.get("data_updated_at"),
                1 if data["is_simulated"] else 0, now_iso(), report_id,
            ),
        )
        conn.commit()
        return {"report_id": report_id, "file_name": file_name, "file_size": size, "summary": summary}
    except Exception as e:
        conn.execute("UPDATE reports SET status='failed', error=?, updated_at=? WHERE id=?", (str(e)[:500], now_iso(), report_id))
        conn.commit()
        raise


def report_generate_task(task_id: int, params: dict) -> dict:
    """Task executor entry for generating a report."""
    from . import tasks as task_service
    report_id = params["report_id"]
    try:
        conn = db.get_connection()
        try:
            result = run_report_generation(conn, report_id)
        finally:
            conn.close()
        return result
    except Exception as e:
        raise


def create_report_record(conn, report_type: str, anchor: date | None, filters: dict | None, created_by: str = "user", task_id: int | None = None) -> dict:
    if report_type not in REPORT_TYPES:
        raise ValueError("报表类型仅支持 daily / weekly / monthly")
    start, end, label = period_for(report_type, anchor)
    ts = now_iso()
    title = f"供应链运营{REPORT_TYPES[report_type]}报告（{label}）"
    mode = data_env.get_mode(conn)
    cur = conn.execute(
        """INSERT INTO reports(report_type, period_start, period_end, period_label, title, filters_json,
           status, data_env, created_by, task_id, created_at, updated_at)
           VALUES(?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?)""",
        (report_type, start.isoformat(), end.isoformat(), label, title, dumps(filters or {}), mode, created_by, task_id, ts, ts),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM reports WHERE id=?", (cur.lastrowid,)).fetchone()
    return dict(row)


def list_reports(limit: int = 100) -> list[dict]:
    mode = data_env.get_mode()
    if mode == data_env.MODE_EXTERNAL:
        return []
    rows = db.query_all(
        "SELECT * FROM reports WHERE data_env=? ORDER BY id DESC LIMIT ?",
        (mode, limit),
    )
    for r in rows:
        r["filters"] = loads(r.pop("filters_json"), {})
        r["summary"] = loads(r.pop("summary_json"), {})
    return rows
