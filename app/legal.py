"""Sample text for the legal pages (About, Contact, DMCA, Terms, Privacy).

It is a starting draft for the site owner to read and edit, not legal advice. Every page is plain data so a
change is one edit here; {site} and {email} are filled in from configuration.
"""
PAGES = {
    "gioi-thieu": ("Giới thiệu", [
        ("{site} là gì?", "{site} là website đọc tiểu thuyết mạng Trung Quốc đã được dịch sang tiếng Việt bằng công cụ dịch tự động (AI). Mục tiêu của website là giúp độc giả Việt Nam tìm và đọc truyện thuận tiện, miễn phí."),
        ("Bản dịch được làm thế nào?", "Văn bản gốc được lấy từ các trang truyện công khai, dịch bằng mô hình ngôn ngữ, rồi hiển thị theo từng chương. Bản dịch tự động có thể còn sai sót hoặc chưa mượt; chúng tôi cải thiện dần theo phản hồi của độc giả."),
        ("Bản quyền", "Quyền tác giả của các tác phẩm thuộc về tác giả và đơn vị giữ bản quyền gốc. {site} không tuyên bố sở hữu nội dung gốc. Nếu bạn là chủ sở hữu và muốn gỡ tác phẩm, xem trang Yêu cầu gỡ nội dung (DMCA)."),
    ]),
    "lien-he": ("Liên hệ", [
        ("Gửi phản hồi", "Mọi góp ý, báo lỗi bản dịch hoặc câu hỏi về tài khoản, vui lòng gửi email tới: {email}."),
        ("Báo cáo bình luận", "Với bình luận vi phạm, hãy dùng nút \"Báo cáo\" ngay dưới bình luận; quản trị viên sẽ xem xét."),
    ]),
    "dmca": ("Yêu cầu gỡ nội dung (DMCA)", [
        ("Nếu bạn là chủ sở hữu bản quyền", "Chúng tôi tôn trọng quyền của tác giả. Nếu bạn cho rằng một nội dung trên {site} vi phạm quyền của mình, hãy gửi yêu cầu qua biểu mẫu tại trang /ban-quyen, hoặc gửi email tới {email} kèm các thông tin sau."),
        ("Thông tin cần có", "1) Tên và thông tin liên hệ của bạn. 2) Địa chỉ (URL) của trang chứa nội dung cần gỡ. 3) Mô tả tác phẩm bạn sở hữu quyền và bằng chứng về quyền đó. 4) Lời xác nhận rằng bạn có thẩm quyền hành động thay mặt chủ sở hữu và các thông tin trên là chính xác."),
        ("Xử lý", "Chúng tôi sẽ xem xét yêu cầu và gỡ nội dung bị khiếu nại trong thời gian sớm nhất sau khi xác minh. Thông tin trong yêu cầu có thể được chuyển cho người đăng nếu pháp luật yêu cầu."),
    ]),
    "dieu-khoan": ("Điều khoản sử dụng", [
        ("Sử dụng website", "Bằng việc truy cập {site}, bạn đồng ý sử dụng website cho mục đích đọc cá nhân, không dùng công cụ tự động để sao chép hàng loạt nội dung và không gây ảnh hưởng tới hoạt động của website."),
        ("Bình luận và tài khoản", "Bạn chịu trách nhiệm về nội dung mình đăng. Chúng tôi có quyền ẩn hoặc xoá bình luận, và khoá tài khoản vi phạm (spam, quảng cáo, xúc phạm, nội dung trái pháp luật)."),
        ("Bản dịch tự động", "Bản dịch do máy thực hiện, được cung cấp \"nguyên trạng\", không đảm bảo chính xác tuyệt đối."),
        ("Thay đổi", "Điều khoản có thể được cập nhật; việc tiếp tục sử dụng website nghĩa là bạn chấp nhận bản cập nhật."),
    ]),
    "chinh-sach-bao-mat": ("Chính sách bảo mật", [
        ("Dữ liệu chúng tôi thu thập", "Khi bạn tạo tài khoản: tên đăng nhập, mật khẩu (lưu dạng băm, không đọc được), tên hiển thị, email (nếu bạn thêm) và dữ liệu đồng bộ (tủ truyện, lịch sử đọc, tuỳ chọn đọc). Khi bạn đăng nhập bằng Google: mã định danh tài khoản Google và email đã xác minh. Khi bạn bình luận: nội dung, tên hiển thị và một mã ẩn danh hoá dùng để chống spam; địa chỉ IP không được lưu nguyên dạng."),
        ("Mục đích sử dụng", "Cung cấp tài khoản và đồng bộ giữa các thiết bị, gửi email đặt lại mật khẩu hoặc thư báo chương mới (nếu bạn bật), chống lạm dụng. Chúng tôi không bán dữ liệu cá nhân."),
        ("Dịch vụ bên thứ ba", "Website có thể dùng Cloudflare (phân phối nội dung, chống bot, thống kê truy cập không dùng cookie), Google (đăng nhập), và nhà cung cấp email giao dịch. Các dịch vụ này xử lý dữ liệu theo chính sách của họ."),
        ("Quyền của bạn", "Bạn có thể xem và sửa hồ sơ, đổi mật khẩu, đăng xuất mọi thiết bị và xoá tài khoản tại trang Tài khoản. Khi xoá, dữ liệu đồng bộ bị xoá; bình luận cũ được giữ lại với tên \"Người dùng đã xoá\". Mọi yêu cầu khác về dữ liệu cá nhân, liên hệ {email}."),
        ("Cookie", "Website dùng cookie phiên để giữ đăng nhập và cookie lịch sử đọc trên thiết bị của bạn. Không dùng cookie quảng cáo."),
    ]),
}
ORDER = ("gioi-thieu", "lien-he", "dmca", "dieu-khoan", "chinh-sach-bao-mat")
