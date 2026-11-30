"""Bộ dữ liệu mẫu offline (trích các điều luật cốt lõi của pháp luật Việt Nam) phục vụ demo khi không có mạng hoặc kiểm thử nhanh."""

from typing import Any, Dict, List

DEMO_DOCUMENTS: List[Dict[str, Any]] = [
    {
        "ten": "Bộ luật Lao động 2019",
        "so_hieu": "45/2019/QH14",
        "loai_van_ban": "Bộ luật",
        "co_quan_ban_hanh": "Quốc hội",
        "ngay_ban_hanh": "20/11/2019",
        "ngay_hieu_luc": "01/01/2021",
        "nam": 2019,
        "tinh_trang_hieu_luc": "Còn hiệu lực",
        "linh_vuc": "Lao động",
        "nguon": "vbpl",
        "url": "https://vbpl.vn/TW/Pages/vbpq-toanvan.aspx?ItemID=139252",
        "text": """Chương I
NHỮNG QUY ĐỊNH CHUNG
Điều 1. Phạm vi điều chỉnh
Bộ luật Lao động quy định tiêu chuẩn lao động; quyền, nghĩa vụ, trách nhiệm của người lao động, người sử dụng lao động, tổ chức đại diện người lao động tại cơ sở, tổ chức đại diện người sử dụng lao động trong quan hệ lao động và các quan hệ khác liên quan trực tiếp đến quan hệ lao động; quản lý nhà nước về lao động.
Điều 8. Các hành vi bị nghiêm cấm trong lĩnh vực lao động
1. Phân biệt đối xử trong lao động.
2. Ngược đãi người lao động, cưỡng bức lao động.
3. Quấy rối tình dục tại nơi làm việc.
Chương III
HỢP ĐỒNG LAO ĐỘNG
Điều 25. Thời gian thử việc
Thời gian thử việc do hai bên thỏa thuận căn cứ vào tính chất và mức độ phức tạp của công việc nhưng chỉ được thử việc một lần đối với một công việc và bảo đảm điều kiện sau đây:
1. Không quá 180 ngày đối với công việc của người quản lý doanh nghiệp theo quy định của Luật Doanh nghiệp.
2. Không quá 60 ngày đối với công việc có chức danh nghề nghiệp cần trình độ chuyên môn, kỹ thuật từ cao đẳng trở lên.
3. Không quá 30 ngày đối với công việc có chức danh nghề nghiệp cần trình độ chuyên môn, kỹ thuật trung cấp, công nhân kỹ thuật, nhân viên nghiệp vụ.
4. Không quá 06 ngày làm việc đối với công việc khác.
Điều 27. Tiền lương trong thời gian thử việc
Tiền lương của người lao động trong thời gian thử việc do hai bên thỏa thuận nhưng ít nhất phải bằng 85% mức lương của công việc đó.
Điều 35. Quyền đơn phương chấm dứt hợp đồng lao động của người lao động
1. Người lao động có quyền đơn phương chấm dứt hợp đồng lao động nhưng phải báo trước cho người sử dụng lao động như sau:
a) Ít nhất 45 ngày nếu làm việc theo hợp đồng lao động không xác định thời hạn;
b) Ít nhất 30 ngày nếu làm việc theo hợp đồng lao động xác định thời hạn có thời hạn từ 12 tháng đến 36 tháng;
c) Ít nhất 03 ngày làm việc nếu làm việc theo hợp đồng lao động xác định thời hạn có thời hạn dưới 12 tháng.
Chương VII
THỜI GIỜ LÀM VIỆC, THỜI GIỜ NGHỈ NGƠI
Điều 105. Thời giờ làm việc bình thường
1. Thời giờ làm việc bình thường không quá 08 giờ trong 01 ngày và không quá 48 giờ trong 01 tuần.
2. Người sử dụng lao động có quyền quy định thời giờ làm việc theo ngày hoặc tuần nhưng phải thông báo cho người lao động biết; trường hợp theo tuần thì thời giờ làm việc bình thường không quá 10 giờ trong 01 ngày và không quá 48 giờ trong 01 tuần.
Điều 112. Nghỉ lễ, tết
1. Người lao động được nghỉ làm việc, hưởng nguyên lương trong những ngày lễ, tết sau đây:
a) Tết Dương lịch: 01 ngày (ngày 01 tháng 01 dương lịch);
b) Tết Âm lịch: 05 ngày;
c) Ngày Chiến thắng: 01 ngày (ngày 30 tháng 4 dương lịch);
d) Ngày Quốc tế lao động: 01 ngày (ngày 01 tháng 5 dương lịch);
đ) Quốc khánh: 02 ngày (ngày 02 tháng 9 dương lịch và 01 ngày liền kề trước hoặc sau);
e) Ngày Giỗ Tổ Hùng Vương: 01 ngày (ngày 10 tháng 3 âm lịch).
Điều 113. Nghỉ hằng năm
1. Người lao động làm việc đủ 12 tháng cho một người sử dụng lao động thì được nghỉ hằng năm, hưởng nguyên lương theo hợp đồng lao động như sau:
a) 12 ngày làm việc đối với người làm công việc trong điều kiện bình thường;
b) 14 ngày làm việc đối với người lao động chưa thành niên, lao động là người khuyết tật, người làm nghề, công việc nặng nhọc, độc hại, nguy hiểm;
c) 16 ngày làm việc đối với người làm nghề, công việc đặc biệt nặng nhọc, độc hại, nguy hiểm.
Điều 169. Tuổi nghỉ hưu
1. Người lao động bảo đảm điều kiện về thời gian đóng bảo hiểm xã hội theo quy định của pháp luật về bảo hiểm xã hội được hưởng lương hưu khi đủ tuổi nghỉ hưu.
2. Tuổi nghỉ hưu của người lao động trong điều kiện lao động bình thường được điều chỉnh theo lộ trình cho đến khi đủ 62 tuổi đối với lao động nam vào năm 2028 và đủ 60 tuổi đối với lao động nữ vào năm 2035.""",
    },
    {
        "ten": "Bộ luật Dân sự 2015",
        "so_hieu": "91/2015/QH13",
        "loai_van_ban": "Bộ luật",
        "co_quan_ban_hanh": "Quốc hội",
        "ngay_ban_hanh": "24/11/2015",
        "ngay_hieu_luc": "01/01/2017",
        "nam": 2015,
        "tinh_trang_hieu_luc": "Còn hiệu lực",
        "linh_vuc": "Dân sự",
        "nguon": "vbpl",
        "url": "https://vbpl.vn/TW/Pages/vbpq-toanvan.aspx?ItemID=95942",
        "text": """PHẦN THỨ NHẤT
QUY ĐỊNH CHUNG
Chương I
NHỮNG QUY ĐỊNH CHUNG
Điều 1. Phạm vi điều chỉnh
Bộ luật này quy định địa vị pháp lý, chuẩn mực pháp lý về cách ứng xử của cá nhân, pháp nhân; quyền, nghĩa vụ về nhân thân và tài sản của cá nhân, pháp nhân trong các quan hệ được hình thành trên cơ sở bình đẳng, tự do ý chí, độc lập về tài sản và tự chịu trách nhiệm.
Điều 20. Người thành niên
1. Người thành niên là người từ đủ mười tám tuổi trở lên.
2. Người thành niên có năng lực hành vi dân sự đầy đủ, trừ trường hợp quy định tại các điều 22, 23 và 24 của Bộ luật này.
Điều 117. Điều kiện có hiệu lực của giao dịch dân sự
1. Giao dịch dân sự có hiệu lực khi có đủ các điều kiện sau đây:
a) Chủ thể có năng lực pháp luật dân sự, năng lực hành vi dân sự phù hợp với giao dịch dân sự được xác lập;
b) Chủ thể tham gia giao dịch dân sự hoàn toàn tự nguyện;
c) Mục đích và nội dung của giao dịch dân sự không vi phạm điều cấm của luật, không trái đạo đức xã hội.
2. Hình thức của giao dịch dân sự là điều kiện có hiệu lực của giao dịch dân sự trong trường hợp luật có quy định.
Điều 468. Lãi suất
1. Lãi suất vay do các bên thỏa thuận. Trường hợp các bên có thỏa thuận về lãi suất thì lãi suất theo thỏa thuận không được vượt quá 20%/năm của khoản tiền vay, trừ trường hợp luật khác có liên quan quy định khác.
2. Trường hợp các bên có thỏa thuận về việc trả lãi, nhưng không xác định rõ lãi suất và có tranh chấp về lãi suất thì lãi suất được xác định bằng 50% mức lãi suất giới hạn quy định tại khoản 1 Điều này tại thời điểm trả nợ.
Điều 651. Người thừa kế theo pháp luật
1. Những người thừa kế theo pháp luật được quy định theo thứ tự sau đây:
a) Hàng thừa kế thứ nhất gồm: vợ, chồng, cha đẻ, mẹ đẻ, cha nuôi, mẹ nuôi, con đẻ, con nuôi của người chết;
b) Hàng thừa kế thứ hai gồm: ông nội, bà nội, ông ngoại, bà ngoại, anh ruột, chị ruột, em ruột của người chết; cháu ruột của người chết mà người chết là ông nội, bà nội, ông ngoại, bà ngoại;
c) Hàng thừa kế thứ ba gồm: cụ nội, cụ ngoại của người chết; bác ruột, chú ruột, cậu ruột, cô ruột, dì ruột của người chết.""",
    },
    {
        "ten": "Luật Doanh nghiệp 2020",
        "so_hieu": "59/2020/QH14",
        "loai_van_ban": "Luật",
        "co_quan_ban_hanh": "Quốc hội",
        "ngay_ban_hanh": "17/06/2020",
        "ngay_hieu_luc": "01/01/2021",
        "nam": 2020,
        "tinh_trang_hieu_luc": "Còn hiệu lực",
        "linh_vuc": "Doanh nghiệp & Đầu tư",
        "nguon": "vbpl",
        "url": "https://vbpl.vn/TW/Pages/vbpq-toanvan.aspx?ItemID=143284",
        "text": """Chương I
NHỮNG QUY ĐỊNH CHUNG
Điều 1. Phạm vi điều chỉnh
Luật này quy định về việc thành lập, tổ chức quản lý, tổ chức lại, giải thể và hoạt động có liên quan của doanh nghiệp, bao gồm công ty trách nhiệm hữu hạn, công ty cổ phần, công ty hợp danh và doanh nghiệp tư nhân; quy định về nhóm công ty.
Điều 17. Quyền thành lập, góp vốn, mua cổ phần, mua phần vốn góp và quản lý doanh nghiệp
1. Tổ chức, cá nhân có quyền thành lập và quản lý doanh nghiệp tại Việt Nam theo quy định của Luật này, trừ trường hợp quy định tại khoản 2 Điều này.
2. Tổ chức, cá nhân sau đây không có quyền thành lập và quản lý doanh nghiệp tại Việt Nam:
a) Cơ quan nhà nước, đơn vị lực lượng vũ trang nhân dân sử dụng tài sản nhà nước để thành lập doanh nghiệp kinh doanh thu lợi riêng cho cơ quan, đơn vị mình;
b) Cán bộ, công chức, viên chức theo quy định của Luật Cán bộ, công chức và Luật Viên chức;
c) Người chưa thành niên; người bị hạn chế năng lực hành vi dân sự; người bị mất năng lực hành vi dân sự.
Điều 46. Công ty trách nhiệm hữu hạn hai thành viên trở lên
1. Công ty trách nhiệm hữu hạn hai thành viên trở lên là doanh nghiệp có từ 02 đến 50 thành viên là tổ chức, cá nhân. Thành viên chịu trách nhiệm về các khoản nợ và nghĩa vụ tài sản khác của doanh nghiệp trong phạm vi số vốn đã góp vào doanh nghiệp.
Điều 47. Góp vốn thành lập công ty và cấp giấy chứng nhận phần vốn góp
2. Thành viên phải góp vốn cho công ty đủ và đúng loại tài sản đã cam kết khi đăng ký thành lập doanh nghiệp trong thời hạn 90 ngày kể từ ngày được cấp Giấy chứng nhận đăng ký doanh nghiệp.
Điều 111. Công ty cổ phần
1. Công ty cổ phần là doanh nghiệp, trong đó:
a) Vốn điều lệ được chia thành nhiều phần bằng nhau gọi là cổ phần;
b) Cổ đông có thể là tổ chức, cá nhân; số lượng cổ đông tối thiểu là 03 và không hạn chế số lượng tối đa;
c) Cổ đông chỉ chịu trách nhiệm về các khoản nợ và nghĩa vụ tài sản khác của doanh nghiệp trong phạm vi số vốn đã góp vào doanh nghiệp.""",
    },
    {
        "ten": "Luật Hôn nhân và Gia đình 2014",
        "so_hieu": "52/2014/QH13",
        "loai_van_ban": "Luật",
        "co_quan_ban_hanh": "Quốc hội",
        "ngay_ban_hanh": "19/06/2014",
        "ngay_hieu_luc": "01/01/2015",
        "nam": 2014,
        "tinh_trang_hieu_luc": "Còn hiệu lực",
        "linh_vuc": "Hôn nhân & Gia đình",
        "nguon": "vbpl",
        "url": "https://vbpl.vn/TW/Pages/vbpq-toanvan.aspx?ItemID=36870",
        "text": """Chương I
NHỮNG QUY ĐỊNH CHUNG
Điều 5. Bảo vệ chế độ hôn nhân và gia đình
2. Cấm các hành vi sau đây:
a) Kết hôn giả tạo, ly hôn giả tạo;
b) Tảo hôn, cưỡng ép kết hôn, lừa dối kết hôn, cản trở kết hôn;
c) Người đang có vợ, có chồng mà kết hôn hoặc chung sống như vợ chồng với người khác.
Chương II
KẾT HÔN
Điều 8. Điều kiện kết hôn
1. Nam, nữ kết hôn với nhau phải tuân theo các điều kiện sau đây:
a) Nam từ đủ 20 tuổi trở lên, nữ từ đủ 18 tuổi trở lên;
b) Việc kết hôn do nam và nữ tự nguyện quyết định;
c) Không bị mất năng lực hành vi dân sự;
d) Việc kết hôn không thuộc một trong các trường hợp cấm kết hôn theo quy định tại các điểm a, b, c và d khoản 2 Điều 5 của Luật này.
2. Nhà nước không thừa nhận hôn nhân giữa những người cùng giới tính.
Điều 33. Tài sản chung của vợ chồng
1. Tài sản chung của vợ chồng gồm tài sản do vợ, chồng tạo ra, thu nhập do lao động, hoạt động sản xuất, kinh doanh, hoa lợi, lợi tức phát sinh từ tài sản riêng và thu nhập hợp pháp khác trong thời kỳ hôn nhân.
Điều 51. Quyền yêu cầu giải quyết ly hôn
1. Vợ, chồng hoặc cả hai người có quyền yêu cầu Tòa án giải quyết ly hôn.
3. Chồng không có quyền yêu cầu ly hôn trong trường hợp vợ đang có thai, sinh con hoặc đang nuôi con dưới 12 tháng tuổi.""",
    },
    {
        "ten": "Luật Trật tự, an toàn giao thông đường bộ 2024",
        "so_hieu": "36/2024/QH15",
        "loai_van_ban": "Luật",
        "co_quan_ban_hanh": "Quốc hội",
        "ngay_ban_hanh": "27/06/2024",
        "ngay_hieu_luc": "01/01/2025",
        "nam": 2024,
        "tinh_trang_hieu_luc": "Còn hiệu lực",
        "linh_vuc": "Giao thông",
        "nguon": "vbpl",
        "url": "https://vbpl.vn/TW/Pages/vbpq-toanvan.aspx?ItemID=168888",
        "text": """Chương I
NHỮNG QUY ĐỊNH CHUNG
Điều 1. Phạm vi điều chỉnh
Luật này quy định về quy tắc, phương tiện, người tham gia giao thông đường bộ, chỉ huy, điều khiển, tuần tra, kiểm soát, giải quyết tai nạn giao thông đường bộ, trách nhiệm quản lý nhà nước và trách nhiệm của cơ quan, tổ chức, cá nhân có liên quan đến trật tự, an toàn giao thông đường bộ.
Điều 9. Các hành vi bị nghiêm cấm
1. Điều khiển xe cơ giới tham gia giao thông đường bộ không có giấy phép lái xe theo quy định của pháp luật.
2. Điều khiển phương tiện tham gia giao thông đường bộ mà trong máu hoặc hơi thở có nồng độ cồn.
3. Điều khiển phương tiện tham gia giao thông đường bộ mà trong cơ thể có chất ma túy hoặc chất kích thích khác mà pháp luật cấm sử dụng.
Điều 58. Điểm của giấy phép lái xe
1. Điểm của giấy phép lái xe được dùng để quản lý việc chấp hành pháp luật về trật tự, an toàn giao thông đường bộ của người lái xe trên hệ thống cơ sở dữ liệu về trật tự, an toàn giao thông đường bộ, bao gồm 12 điểm.
2. Giấy phép lái xe chưa bị trừ hết điểm và không bị trừ điểm trong thời hạn 12 tháng từ ngày bị trừ điểm gần nhất thì được phục hồi đủ 12 điểm.
Điều 59. Tuổi, sức khỏe của người điều khiển phương tiện tham gia giao thông đường bộ
1. Độ tuổi của người lái xe, người điều khiển xe máy chuyên dùng được quy định như sau:
a) Người đủ 16 tuổi trở lên được điều khiển xe gắn máy;
b) Người đủ 18 tuổi trở lên được cấp giấy phép lái xe hạng A1, A, B1, B, C1.""",
    },
    {
        "ten": "Luật An ninh mạng 2018",
        "so_hieu": "24/2018/QH14",
        "loai_van_ban": "Luật",
        "co_quan_ban_hanh": "Quốc hội",
        "ngay_ban_hanh": "12/06/2018",
        "ngay_hieu_luc": "01/01/2019",
        "nam": 2018,
        "tinh_trang_hieu_luc": "Còn hiệu lực",
        "linh_vuc": "An ninh mạng & Công nghệ",
        "nguon": "vbpl",
        "url": "https://vbpl.vn/TW/Pages/vbpq-toanvan.aspx?ItemID=129944",
        "text": """Chương I
NHỮNG QUY ĐỊNH CHUNG
Điều 1. Phạm vi điều chỉnh
Luật này quy định về hoạt động bảo vệ an ninh quốc gia và bảo đảm trật tự, an toàn xã hội trên không gian mạng; trách nhiệm của cơ quan, tổ chức, cá nhân có liên quan.
Điều 8. Các hành vi bị nghiêm cấm về an ninh mạng
1. Sử dụng không gian mạng để thực hiện hành vi sau đây:
a) Tổ chức, hoạt động, câu kết, xúi giục, mua chuộc, lừa gạt, lôi kéo, đào tạo, huấn luyện người chống Nhà nước Cộng hòa xã hội chủ nghĩa Việt Nam;
b) Xuyên tạc lịch sử, phủ nhận thành tựu cách mạng, phá hoại khối đại đoàn kết toàn dân tộc;
c) Thông tin sai sự thật gây hoang mang trong Nhân dân, gây thiệt hại cho hoạt động kinh tế - xã hội.
Điều 26. Bảo đảm an toàn thông tin trên không gian mạng
3. Doanh nghiệp trong nước và ngoài nước cung cấp dịch vụ trên mạng viễn thông, mạng Internet, các dịch vụ gia tăng trên không gian mạng tại Việt Nam có hoạt động thu thập, khai thác, phân tích, xử lý dữ liệu về thông tin cá nhân phải lưu trữ dữ liệu này tại Việt Nam trong thời gian theo quy định của Chính phủ.""",
    },
    {
        "ten": "Luật Đất đai 2024",
        "so_hieu": "31/2024/QH15",
        "loai_van_ban": "Luật",
        "co_quan_ban_hanh": "Quốc hội",
        "ngay_ban_hanh": "18/01/2024",
        "ngay_hieu_luc": "01/08/2024",
        "nam": 2024,
        "tinh_trang_hieu_luc": "Còn hiệu lực",
        "linh_vuc": "Đất đai & Bất động sản",
        "nguon": "vbpl",
        "url": "https://vbpl.vn/TW/Pages/vbpq-toanvan.aspx?ItemID=166580",
        "text": """Chương I
QUY ĐỊNH CHUNG
Điều 1. Phạm vi điều chỉnh
Luật này quy định về chế độ sở hữu đất đai, quyền hạn và trách nhiệm của Nhà nước đại diện chủ sở hữu toàn dân về đất đai và thống nhất quản lý về đất đai, chế độ quản lý và sử dụng đất đai, quyền và nghĩa vụ của công dân, người sử dụng đất đối với đất đai thuộc lãnh thổ của nước Cộng hòa xã hội chủ nghĩa Việt Nam.
Điều 12. Sở hữu đất đai
Đất đai thuộc sở hữu toàn dân do Nhà nước đại diện chủ sở hữu và thống nhất quản lý. Nhà nước trao quyền sử dụng đất cho người sử dụng đất theo quy định của Luật này.
Điều 26. Quyền chung của người sử dụng đất
1. Được cấp Giấy chứng nhận quyền sử dụng đất, quyền sở hữu tài sản gắn liền với đất khi có đủ điều kiện theo quy định của pháp luật về đất đai.
2. Hưởng thành quả lao động, kết quả đầu tư trên đất sử dụng hợp pháp.
3. Được Nhà nước bảo hộ khi người khác xâm phạm quyền, lợi ích hợp pháp về đất đai của mình.
4. Được bồi thường, hỗ trợ, tái định cư khi Nhà nước thu hồi đất theo quy định của Luật này.
Điều 171. Đất sử dụng ổn định lâu dài
Người sử dụng đất được sử dụng đất ổn định lâu dài trong các trường hợp sau đây:
1. Đất ở.
2. Đất nông nghiệp do cộng đồng dân cư sử dụng.""",
    },
]
