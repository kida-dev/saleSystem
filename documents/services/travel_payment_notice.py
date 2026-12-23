"""振込予定通知の本文を作る純粋関数。ここでは送信しない。"""
from django.utils import timezone


def build_payment_notice(*, report=None, settlement=None, sample=False):
    subject = '【小林西高等学校】復命書承認完了・出張旅費振込予定のお知らせ'
    if sample:
        name, day, purpose, payment, amount = 'サンプル教員', '2026/10/10', '研修会参加（サンプル）', '2026/11/20', 14600
    else:
        if report is None or settlement is None:
            raise ValueError('復命書と旅費精算が必要です。')
        order = report.travel_order
        name = order.responsible_teacher.name
        day = timezone.localtime(order.start_datetime).strftime('%Y/%m/%d')
        purpose = f'{order.destination_area}／{order.destination_name}：{order.purpose}'
        payment = settlement.payment_date.strftime('%Y/%m/%d') if settlement.payment_date else '未定（事務室へご確認ください）'
        amount = settlement.total_yen
    body = (f'{name} 様\n\n'
            '復命書の最終承認が完了しました。出張旅費のお支払い予定をお知らせします。\n\n'
            f'出張者：{name}\n出張日：{day}\n用務：{purpose}\n\n'
            f'振込予定日：{payment}\n振込予定金額：{amount:,}円\n\n'
            '※本通知は振込予定のご案内であり、実際の振込完了を示すものではありません。\n'
            '※振込予定日は変更される場合があります。\n\n'
            '小林西高等学校 教務支援システム')
    return subject, body
