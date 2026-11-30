"""Unit tests cho Cleaner, Parser cấu trúc luật (>= 5 văn bản mẫu), Quality Report và Rule-based Labeling."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.pipeline.clean import clean_legal_text
from app.pipeline.parse import parse_legal_structure, filter_nodes_by_scope
from app.pipeline.quality import evaluate_document_quality
from app.pipeline.label import label_document_rule_based


SAMPLE_LAWS = [
    (
        "Bộ luật Dân sự 2015",
        """
        PHẦN THỨ NHẤT
        QUY ĐỊNH CHUNG
        Chương I
        NHỮNG QUY ĐỊNH CHUNG
        Điều 1. Phạm vi điều chỉnh
        Bộ luật này quy định địa vị pháp lý, chuẩn mực pháp lý về cách ứng xử của cá nhân, pháp nhân.
        Điều 2. Công nhận, tôn trọng, bảo vệ và bảo đảm quyền dân sự
        1. Ở nước Cộng hòa xã hội chủ nghĩa Việt Nam, các quyền dân sự được công nhận, tôn trọng, bảo vệ và bảo đảm theo Hiến pháp và pháp luật.
        2. Quyền dân sự chỉ có thể bị hạn chế theo quy định của luật trong trường hợp cần thiết vì lý do quốc phòng, an ninh quốc gia.
        Điều 3. Các nguyên tắc cơ bản của pháp luật dân sự
        1. Mọi cá nhân, pháp nhân đều bình đẳng, không được lấy bất kỳ lý do nào để phân biệt đối xử.
        """,
        3,
    ),
    (
        "Bộ luật Lao động 2019",
        """
        Chương I
        NHỮNG QUY ĐỊNH CHUNG
        Điều
        1. Phạm vi điều chỉnh
        Bộ luật Lao động quy định tiêu chuẩn lao động; quyền, nghĩa vụ, trách nhiệm của người lao động, người sử dụng lao động.
        Điều 2. Đối tượng áp dụng
        1. Người lao động, người học nghề, người tập nghề và người làm việc không có quan hệ lao động.
        2. Người sử dụng lao động.
        Điều 8. Các hành vi bị nghiêm cấm trong lĩnh vực lao động
        1. Phân biệt đối xử trong lao động.
        a) Phân biệt đối xử về giới tính;
        b) Phân biệt đối xử về dân tộc;
        đ) Các hành vi phân biệt đối xử khác theo quy định của pháp luật.
        """,
        3,
    ),
    (
        "Luật Doanh nghiệp 2020",
        """
        <div><script>alert('ads')</script>
        <p>Chương I: NHỮNG QUY ĐỊNH CHUNG</p>
        <p>Mục 1: Quy định chung về doanh nghiệp</p>
        <p>Điều 1. Phạm vi điều chỉnh</p>
        <p>Luật này quy định về việc thành lập, tổ chức quản lý, tổ chức lại, giải thể doanh nghiệp.</p>
        <p>Điều 4. Giải thích từ ngữ</p>
        <p>Trong Luật này, các từ ngữ dưới đây được hiểu như sau:</p>
        <p>1. Cổ đông là cá nhân, tổ chức sở hữu ít nhất một cổ phần của công ty cổ phần.</p>
        <p>2. Công ty trách nhiệm hữu hạn bao gồm công ty trách nhiệm hữu hạn một thành viên và hai thành viên trở lên.</p>
        </div>
        """,
        2,
    ),
    (
        "Luật Trật tự, an toàn giao thông đường bộ 2024",
        """
        Chương I
        NHỮNG QUY ĐỊNH CHUNG
        Điều 1. Phạm vi điều chỉnh
        Luật này quy định về quy tắc, phương tiện, người tham gia giao thông đường bộ.
        Điều 9. Các hành vi bị nghiêm cấm
        1. Điều khiển xe cơ giới tham gia giao thông đường bộ không có giấy phép lái xe theo quy định.
        2. Điều khiển phương tiện tham gia giao thông đường bộ mà trong máu hoặc hơi thở có nồng độ cồn.
        Điều 10. Quy tắc chung
        1. Người tham gia giao thông đường bộ phải đi bên phải theo chiều đi của mình.
        """,
        3,
    ),
    (
        "Luật An ninh mạng 2018",
        """
        Chương I
        NHỮNG QUY ĐỊNH CHUNG
        Điều 1. Phạm vi điều chỉnh
        Luật này quy định về hoạt động bảo vệ an ninh quốc gia và bảo đảm trật tự, an toàn xã hội trên không gian mạng.
        Điều 2. Giải thích từ ngữ
        1. An ninh mạng là sự bảo đảm hoạt động trên không gian mạng không gây phương hại đến an ninh quốc gia.
        Điều 8. Các hành vi bị nghiêm cấm về an ninh mạng
        1. Sử dụng không gian mạng để thực hiện hành vi chống Nhà nước.
        Điều 43. Hiệu lực thi hành
        Luật này có hiệu lực thi hành từ ngày 01 tháng 01 năm 2019. Phạt tiền từ 10 triệu đồng đến 20 triệu đồng trong thời hạn 15 ngày làm việc.
        """,
        4,
    ),
]


def test_clean_and_parse_five_sample_laws():
    for title, raw, expected_articles in SAMPLE_LAWS:
        cleaned = clean_legal_text(raw)
        assert "<script>" not in cleaned
        nodes = parse_legal_structure(cleaned)
        dieu_nodes = [n for n in nodes if n.level == "dieu"]
        assert len(dieu_nodes) == expected_articles, f"{title}: expected {expected_articles}, got {len(dieu_nodes)}"


def test_parser_hierarchy_and_points():
    cleaned = clean_legal_text(SAMPLE_LAWS[1][1])
    nodes = parse_legal_structure(cleaned)
    levels = {n.level for n in nodes}
    assert {"chuong", "dieu", "khoan", "diem"}.issubset(levels)
    diem_nodes = [n for n in nodes if n.level == "diem"]
    assert any(n.so_thu_tu == "đ" for n in diem_nodes)


def test_filter_nodes_by_scope():
    text = "\n".join(
        [
            "Chương I",
            "QUY ĐỊNH CHUNG",
            *[f"Điều {i}. Quy định thứ {i}\n1. Nội dung khoản 1 của điều {i}." for i in range(1, 21)],
            "Chương II",
            "QUY ĐỊNH CỤ THỂ",
            *[f"Điều {i}. Quy định thứ {i}\n1. Nội dung khoản 1 của điều {i}." for i in range(21, 31)],
        ]
    )
    nodes = parse_legal_structure(clean_legal_text(text))

    # first_n = 5
    f_nodes, desc = filter_nodes_by_scope(nodes, detail_mode="first_n", first_n=5)
    assert len([n for n in f_nodes if n.level == "dieu"]) == 5
    assert "5" in desc

    # range 10..20
    r_nodes, desc = filter_nodes_by_scope(nodes, detail_mode="range", article_start=10, article_end=20)
    art_nums = [n.article_number for n in r_nodes if n.level == "dieu"]
    assert art_nums == list(range(10, 21))

    # chapters II
    c_nodes, _ = filter_nodes_by_scope(nodes, detail_mode="chapters", selected_chapters=["II"])
    art_nums_c = [n.article_number for n in c_nodes if n.level == "dieu"]
    assert art_nums_c == list(range(21, 31))

    # metadata_only
    m_nodes, _ = filter_nodes_by_scope(nodes, detail_mode="metadata_only")
    assert m_nodes == []


def test_quality_report_and_rule_labeling():
    cleaned = clean_legal_text(SAMPLE_LAWS[4][1])
    nodes = parse_legal_structure(cleaned)
    meta = {"ten": "Luật An ninh mạng 2018", "so_hieu": "24/2018/QH14", "nam": 2018, "loai_van_ban": "Luật"}

    report = evaluate_document_quality(meta, cleaned, nodes)
    assert report["stats"]["articles"] == 4
    assert len(report["warnings"]) >= 1  # thiếu các điều từ 3..7, 9..42

    labels = label_document_rule_based(meta, cleaned, nodes)
    categories = {lb["category"] for lb in labels}
    assert "linh_vuc" in categories
    assert "loai_dieu_khoan" in categories
    assert "thuc_the" in categories
    assert any(lb["value"] == "An ninh mạng & Công nghệ" for lb in labels if lb["category"] == "linh_vuc")
