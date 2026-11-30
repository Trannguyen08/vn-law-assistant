"""Parser tách cây cấu trúc văn bản pháp luật Việt Nam (Phần -> Chương -> Mục -> Điều -> Khoản -> Điểm)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

# Regex nhận diện các cấp cấu trúc luật tiếng Việt
RE_PHAN = re.compile(
    r"^(?:PHẦN|Phần)\s+(?:THỨ\s+)?([IVXLC]+|\d+|NHẤT|HAI|BA|TƯ|NĂM|SÁU|BẢY|TÁM|CHÍN|MƯỜI)(?:\s*[:.\-]\s*(.*))?$",
    re.IGNORECASE,
)
RE_CHUONG = re.compile(
    r"^(?:CHƯƠNG|Chương)\s+([IVXLC]+|\d+)(?:\s*[:.\-]\s*(.*))?$"
)
RE_MUC = re.compile(
    r"^(?:MỤC|Mục)\s+(\d+|[IVXLC]+)(?:\s*[:.\-]\s*(.*))?$"
)
RE_DIEU = re.compile(
    r"^Điều\s+(\d+[a-z]?)(?:\s*[\.:]\s*(.*)|\s*)$"
)
RE_KHOAN = re.compile(
    r"^(\d+)\.\s+(.+)$"
)
RE_DIEM = re.compile(
    r"^([a-zđ])\)\s+(.+)$"
)


@dataclass
class ParsedNode:
    """Một nút trong cây cấu trúc văn bản pháp luật."""

    temp_id: int
    parent_temp_id: Optional[int]
    level: str  # phan | chuong | muc | dieu | khoan | diem
    so_thu_tu: str
    tieu_de: str = ""
    noi_dung: str = ""
    article_number: Optional[int] = None
    thu_tu: int = 0
    chapter_label: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "temp_id": self.temp_id,
            "parent_temp_id": self.parent_temp_id,
            "level": self.level,
            "so_thu_tu": self.so_thu_tu,
            "article_number": self.article_number,
            "tieu_de": self.tieu_de,
            "noi_dung": self.noi_dung,
            "thu_tu": self.thu_tu,
        }


def _extract_article_int(so_thu_tu: str) -> Optional[int]:
    m = re.match(r"(\d+)", so_thu_tu)
    return int(m.group(1)) if m else None


def parse_legal_structure(clean_text: str) -> List[ParsedNode]:
    """
    Tách văn bản sạch thành danh sách ParsedNode theo cấu trúc:
    Phần -> Chương -> Mục -> Điều -> Khoản -> Điểm.
    """
    if not clean_text or not clean_text.strip():
        return []

    lines = [ln.strip() for ln in clean_text.split("\n")]
    nodes: List[ParsedNode] = []

    current_phan: Optional[ParsedNode] = None
    current_chuong: Optional[ParsedNode] = None
    current_muc: Optional[ParsedNode] = None
    current_dieu: Optional[ParsedNode] = None
    current_khoan: Optional[ParsedNode] = None
    current_diem: Optional[ParsedNode] = None

    pending_heading_node: Optional[ParsedNode] = None

    def add_node(
        parent: Optional[ParsedNode],
        level: str,
        so_thu_tu: str,
        tieu_de: str = "",
        noi_dung: str = "",
        article_number: Optional[int] = None,
    ) -> ParsedNode:
        node = ParsedNode(
            temp_id=len(nodes) + 1,
            parent_temp_id=parent.temp_id if parent else None,
            level=level,
            so_thu_tu=so_thu_tu,
            tieu_de=tieu_de.strip(),
            noi_dung=noi_dung.strip(),
            article_number=article_number,
            thu_tu=len(nodes) + 1,
            chapter_label=current_chuong.so_thu_tu if current_chuong else None,
        )
        nodes.append(node)
        return node

    for line in lines:
        if not line:
            continue

        # 1. Kiểm tra Phần
        m_phan = RE_PHAN.match(line)
        if m_phan and len(line) < 160:
            so = m_phan.group(1).strip()
            td = (m_phan.group(2) or "").strip()
            current_phan = add_node(None, "phan", so, tieu_de=td)
            current_chuong = None
            current_muc = None
            current_dieu = None
            current_khoan = None
            current_diem = None
            pending_heading_node = current_phan if not td else None
            continue

        # 2. Kiểm tra Chương
        m_chuong = RE_CHUONG.match(line)
        if m_chuong and len(line) < 160:
            so = m_chuong.group(1).strip()
            td = (m_chuong.group(2) or "").strip()
            current_chuong = add_node(current_phan, "chuong", so, tieu_de=td)
            current_chuong.chapter_label = so
            current_muc = None
            current_dieu = None
            current_khoan = None
            current_diem = None
            pending_heading_node = current_chuong if not td else None
            continue

        # 3. Kiểm tra Mục
        m_muc = RE_MUC.match(line)
        if m_muc and len(line) < 160:
            so = m_muc.group(1).strip()
            td = (m_muc.group(2) or "").strip()
            parent = current_chuong or current_phan
            current_muc = add_node(parent, "muc", so, tieu_de=td)
            current_dieu = None
            current_khoan = None
            current_diem = None
            pending_heading_node = current_muc if not td else None
            continue

        # 4. Kiểm tra Điều
        m_dieu = RE_DIEU.match(line)
        if m_dieu:
            pending_heading_node = None
            so = m_dieu.group(1).strip()
            rest = (m_dieu.group(2) or "").strip()
            parent = current_muc or current_chuong or current_phan
            art_num = _extract_article_int(so)
            current_dieu = add_node(
                parent,
                "dieu",
                so,
                tieu_de=rest,
                noi_dung="",
                article_number=art_num,
            )
            current_khoan = None
            current_diem = None
            continue

        # Nếu dòng ngay sau tiêu đề Phần/Chương/Mục chưa có tên (vd: CHƯƠNG I \n NHỮNG QUY ĐỊNH CHUNG)
        if pending_heading_node is not None:
            if not RE_KHOAN.match(line) and not RE_DIEM.match(line) and len(line) < 200:
                pending_heading_node.tieu_de = line
                pending_heading_node = None
                continue
            pending_heading_node = None

        # 5. Kiểm tra Khoản (chỉ bên trong Điều)
        if current_dieu is not None:
            m_khoan = RE_KHOAN.match(line)
            if m_khoan:
                so = m_khoan.group(1).strip()
                content = m_khoan.group(2).strip()
                current_khoan = add_node(
                    current_dieu,
                    "khoan",
                    so,
                    tieu_de=f"Khoản {so}",
                    noi_dung=content,
                    article_number=current_dieu.article_number,
                )
                current_diem = None
                continue

            # 6. Kiểm tra Điểm (bên trong Khoản hoặc trực tiếp dưới Điều)
            m_diem = RE_DIEM.match(line)
            if m_diem:
                so = m_diem.group(1).strip()
                content = m_diem.group(2).strip()
                parent = current_khoan or current_dieu
                current_diem = add_node(
                    parent,
                    "diem",
                    so,
                    tieu_de=f"Điểm {so}",
                    noi_dung=content,
                    article_number=current_dieu.article_number,
                )
                continue

            # Dòng văn bản tiếp nối của nút hiện tại
            target = current_diem or current_khoan or current_dieu
            target.noi_dung = f"{target.noi_dung}\n{line}".strip() if target.noi_dung else line

    # Tổng hợp nội dung đầy đủ cho mỗi Điều (nếu Điều có các Khoản/Điểm con mà noi_dung trống)
    children_map: Dict[int, List[ParsedNode]] = {}
    for n in nodes:
        if n.parent_temp_id is not None:
            children_map.setdefault(n.parent_temp_id, []).append(n)

    for n in nodes:
        if n.level == "dieu":
            parts = []
            if n.noi_dung:
                parts.append(n.noi_dung)
            for child in children_map.get(n.temp_id, []):
                if child.level == "khoan":
                    parts.append(f"{child.so_thu_tu}. {child.noi_dung}")
                    for gchild in children_map.get(child.temp_id, []):
                        if gchild.level == "diem":
                            parts.append(f"  {gchild.so_thu_tu}) {gchild.noi_dung}")
                elif child.level == "diem":
                    parts.append(f"  {child.so_thu_tu}) {child.noi_dung}")
            if parts and not n.noi_dung:
                n.noi_dung = "\n".join(parts)

    return nodes


def filter_nodes_by_scope(
    nodes: List[ParsedNode],
    detail_mode: str = "full",
    first_n: Optional[int] = None,
    article_start: Optional[int] = None,
    article_end: Optional[int] = None,
    selected_chapters: Optional[List[str]] = None,
) -> tuple[List[ParsedNode], str]:
    """
    Lọc danh sách node theo mức chi tiết người dùng chọn trong Job:
    - full: toàn bộ nội dung
    - metadata_only: chỉ metadata (không lưu node nội dung)
    - first_n: chỉ N Điều đầu tiên
    - range: khoảng Điều từ article_start đến article_end
    - chapters: chỉ các Chương được chọn (ví dụ ['I', 'II'])
    """
    if detail_mode == "metadata_only":
        return [], "Chỉ metadata"

    if detail_mode == "full" or not nodes:
        return nodes, "Toàn bộ văn bản"

    node_by_id = {n.temp_id: n for n in nodes}
    kept_article_ids = set()
    scope_desc = "Toàn bộ văn bản"

    if detail_mode == "first_n" and first_n and first_n > 0:
        dieu_nodes = [n for n in nodes if n.level == "dieu"][:first_n]
        kept_article_ids = {n.temp_id for n in dieu_nodes}
        scope_desc = f"{first_n} Điều đầu tiên"
    elif detail_mode == "range":
        start = article_start or 1
        end = article_end or 999999
        for n in nodes:
            if n.level == "dieu" and n.article_number is not None:
                if start <= n.article_number <= end:
                    kept_article_ids.add(n.temp_id)
        scope_desc = f"Điều {start} - Điều {end}"
    elif detail_mode == "chapters" and selected_chapters:
        wanted = {c.strip().upper() for c in selected_chapters if c.strip()}
        for n in nodes:
            if n.level == "dieu" and n.chapter_label and n.chapter_label.upper() in wanted:
                kept_article_ids.add(n.temp_id)
        scope_desc = f"Chương {', '.join(selected_chapters)}"
    else:
        return nodes, scope_desc

    # Giữ lại các Điều đạt điều kiện, cùng toàn bộ con (Khoản/Điểm) và tổ tiên (Phần/Chương/Mục)
    kept_ids = set(kept_article_ids)

    # Thêm tổ tiên
    for aid in list(kept_article_ids):
        curr = node_by_id.get(aid)
        while curr and curr.parent_temp_id:
            kept_ids.add(curr.parent_temp_id)
            curr = node_by_id.get(curr.parent_temp_id)

    # Thêm con cháu (Khoản, Điểm)
    changed = True
    while changed:
        changed = False
        for n in nodes:
            if n.temp_id not in kept_ids and n.parent_temp_id in kept_ids:
                if n.level in ("khoan", "diem"):
                    kept_ids.add(n.temp_id)
                    changed = True

    filtered = [n for n in nodes if n.temp_id in kept_ids]
    for idx, n in enumerate(filtered, start=1):
        n.thu_tu = idx
    return filtered, scope_desc
