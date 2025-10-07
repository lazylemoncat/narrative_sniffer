import json
from pathlib import Path
from typing import Dict, Iterable, List, Sequence, Union

from openpyxl import load_workbook


def parse_mapping(value: Union[str, Dict[str, str]]) -> Dict[str, str]:
    """解析列名映射，支持直接传入字典、JSON 字符串或 JSON 文件路径。"""

    if isinstance(value, dict):
        source = value
    else:
        path = Path(str(value))
        if path.exists():
            raw = path.read_text(encoding="utf-8")
        else:
            raw = str(value)
        try:
            source = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise SystemExit(f"无法解析列名映射：{exc}") from exc

    if not isinstance(source, dict) or not source:
        raise SystemExit("列名映射必须是非空字典，例如 {'原列名': '字段名'}")

    normalized: Dict[str, str] = {}
    for src, dst in source.items():
        if not isinstance(src, str) or not isinstance(dst, str):
            raise SystemExit("映射字典的键值都必须是字符串。")
        normalized[src.strip()] = dst.strip()
    return normalized


def load_rows(excel_path: Path, sheet: str | None) -> Iterable[Sequence]:
    workbook = load_workbook(excel_path, data_only=True, read_only=True)
    worksheet = workbook[sheet] if sheet else workbook.active
    if worksheet is None:
        raise SystemExit(f"工作表不存在：{sheet}")
    return worksheet.iter_rows(values_only=True)


def convert_rows(rows: Iterable[Sequence], mapping: Dict[str, str]) -> List[Dict[str, object]]:
    rows = list(rows)
    if not rows:
        return []

    header = [str(cell).strip() if cell is not None else "" for cell in rows[0]]
    index_map: Dict[str, int] = {}
    for column_name, field_name in mapping.items():
        if column_name not in header:
            raise SystemExit(f"Excel 中未找到列：{column_name}")
        index_map[field_name] = header.index(column_name)

    results: List[Dict[str, object]] = []
    for raw_row in rows[1:]:
        if raw_row is None:
            continue
        if all(cell is None or (isinstance(cell, str) and not cell.strip()) for cell in raw_row):
            continue
        item: Dict[str, object] = {}
        for field_name, idx in index_map.items():
            value = raw_row[idx] if idx < len(raw_row) else None
            item[field_name] = value
        results.append(item)
    return results


def write_jsonl(output_path: Path, records: Iterable[Dict[str, object]]) -> None:
    with output_path.open("w", encoding="utf-8") as fh:
        for record in records:
            fh.write(json.dumps(record, ensure_ascii=False))
            fh.write("\n")


def main() -> None:
    """修改下方参数后运行此脚本，将 Excel 转换为 JSONL。"""

    excel_path = Path("Crypto_Alpha_Hunters_KOLs.xlsx")
    output_path = Path("kol_list.jsonl")
    column_mapping = {
        "Tier": "tier",
        "推特号": "username",
        "粉丝数": "fans",
        "角色 / 定位": "role",
        "代表战绩": "achievement",
        "备注": "note",
    }
    sheet_name: str | None = None  # 若需指定工作表名称

    if not excel_path.exists():
        raise SystemExit(f"Excel 文件不存在：{excel_path}")

    mapping = parse_mapping(column_mapping)
    rows = load_rows(excel_path, sheet_name)
    records = convert_rows(rows, mapping)
    write_jsonl(output_path, records)


if __name__ == "__main__":
    main()
