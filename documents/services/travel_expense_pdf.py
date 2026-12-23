"""旅行命令・旅費精算報告書。DBへの書き込みなし。"""
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer, KeepTogether
from django.utils import timezone

FONT = 'HeiseiKakuGo-W5'
pdfmetrics.registerFont(UnicodeCIDFont(FONT))


def _text(value):
    return escape(str(value if value is not None else '—')).replace('\n', '<br/>')


def _dt(value):
    if not value:
        return '—'
    if timezone.is_aware(value):
        value = timezone.localtime(value)
    return value.strftime('%Y/%m/%d %H:%M')


def _make_pdf(buffer, data, final):
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=17*mm, rightMargin=17*mm,
                            topMargin=17*mm, bottomMargin=17*mm, title='旅行命令・旅費精算報告書')
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name='JPTitle', fontName=FONT, fontSize=15, leading=23, spaceAfter=5, alignment=TA_CENTER))
    styles.add(ParagraphStyle(name='JPSection', fontName=FONT, fontSize=10, leading=16, spaceBefore=6, spaceAfter=3, textColor=colors.HexColor('#176477')))
    styles.add(ParagraphStyle(name='JPBody', fontName=FONT, fontSize=8.2, leading=13, wordWrap='CJK'))
    styles.add(ParagraphStyle(name='JPSmall', fontName=FONT, fontSize=7.2, leading=10, wordWrap='CJK'))
    P=lambda x, small=False: Paragraph(_text(x), styles['JPSmall' if small else 'JPBody'])
    story=[Paragraph('旅行命令・旅費精算報告書', styles['JPTitle']),
           P('小林西高等学校　／　帳票番号：旅行命令 #' + str(data['id']) + ('　【正式・承認完了】' if final else '　【確認用・未承認】')),
           Paragraph('1．旅行命令・出張実績',styles['JPSection'])]
    def grid(rows, widths=None, header=False):
        tab=Table([[P(v,True) for v in row] for row in rows], colWidths=widths, repeatRows=1 if header else 0, hAlign='LEFT')
        rules=[('VALIGN',(0,0),(-1,-1),'TOP'),('GRID',(0,0),(-1,-1),0.35,colors.HexColor('#c9d5dd')),
               ('LEFTPADDING',(0,0),(-1,-1),7),('RIGHTPADDING',(0,0),(-1,-1),7),
               ('TOPPADDING',(0,0),(-1,-1),2),('BOTTOMPADDING',(0,0),(-1,-1),2)]
        if header:rules.append(('BACKGROUND',(0,0),(-1,0),colors.HexColor('#e8f1f4')))
        tab.setStyle(TableStyle(rules));story.append(tab)
    grid([['出張者',data['name']],['期間',data['period']],['用務地',data['destination']],['用務',data['purpose']],
          ['往路',data['outbound']],['復路',data['inbound']],['移動総距離',data['distance']],
          ['復命事項',data['report_content']]], [36*mm,140*mm])
    story.append(Paragraph('2．旅費精算明細',styles['JPSection']))
    rows=[['区分','内容','数量・距離','単価','金額']]
    for x in data['items']:
        rows.append([x['category'],x['description'],x['quantity'],x['unit_price'],f"{x['amount']:,}円"])
    rows.append(['合計','','','',f"{data['total']:,}円"])
    grid(rows,[32*mm,58*mm,28*mm,25*mm,33*mm],True)
    story.append(Paragraph('3．会計・支払',styles['JPSection']))
    grid([['支出元',data['source']],['振込予定日',data['payment_date']],['会計確定日時',data['finalized_at']],
          ['会計確定者',data['finalized_by']]], [36*mm,140*mm])
    story.append(Paragraph('4．承認・確認記録',styles['JPSection']))
    rows=[['旅行命令書：担当者・状態','確認日時','復命書：担当者・状態','確認日時']]
    from itertools import zip_longest
    for left,right in zip_longest(data['order_history'],data['post_history'],fillvalue=['','','']):
        rows.append([f'{left[1]} {left[2]}',left[0],f'{right[1]} {right[2]}',right[0]])
    grid(rows,[51*mm,37*mm,51*mm,37*mm],True)
    story.append(P('※日時はシステムに記録された確認・承認操作日時です。',True))
    def footer(canvas,document):
        canvas.saveState();canvas.setFont(FONT,8)
        canvas.drawString(17*mm,11*mm,'小林西高等学校｜旅行命令・旅費精算報告書')
        canvas.drawRightString(193*mm,11*mm,f'{document.page} ページ')
        canvas.restoreState()
    doc.build(story,onFirstPage=footer,onLaterPages=footer)


def _actor(user):
    if user is None:return '—'
    try:
        t=user.publicity_teacher
        return t.name
    except Exception:
        return user.get_username()


def build_audit_pdf(buffer, *, report, settlement, items, final):
    order=report.travel_order
    oh=[]
    ph=[]
    for s in order.approval_steps.select_related('approver').order_by('step_order'):
        oh.append([_dt(s.approved_at),s.approver.name,s.get_status_display()])
    for s in report.office_checks.select_related('checker').order_by('step_order'):
        ph.append([_dt(s.checked_at),s.checker.name,s.get_status_display()])
    for s in report.approval_steps.select_related('approver').order_by('step_order'):
        ph.append([_dt(s.approved_at),s.approver.name,s.get_status_display()])
    data={
        'id':order.pk,'name':order.responsible_teacher.name,
        'period':f'{_dt(order.start_datetime)} ～ {_dt(order.end_datetime)}',
        'destination':f'{order.destination_area}／{order.destination_name}',
        'purpose':order.purpose,
        'outbound':f'{report.get_outbound_vehicle_display()}・{report.outbound_distance_km} km',
        'inbound':f'{report.get_inbound_vehicle_display()}・{report.inbound_distance_km} km',
        'distance':f'{report.travel_distance_km} km','report_content':report.report_content or '記載なし',
        'items':[{'category':i.get_category_display(),'description':i.description or '—',
                  'quantity':str(i.quantity) if i.quantity is not None else '—',
                  'unit_price':str(i.unit_price) if i.unit_price is not None else '—',
                  'amount':i.amount_yen} for i in items],
        'total':settlement.total_yen,
        'source':settlement.get_source_display() + (f'（{settlement.source_other}）' if settlement.source_other else ''),
        'payment_date':settlement.payment_date.strftime('%Y/%m/%d') if settlement.payment_date else '未定',
        'finalized_at':_dt(settlement.finalized_at),'finalized_by':_actor(settlement.finalized_by),
        'order_history':oh or [['—','—','記録なし']], 'post_history':ph or [['—','—','記録なし']],
    }
    _make_pdf(buffer,data,final)


def build_sample_pdf(buffer):
    data={'id':'SAMPLE','name':'サンプル教員','period':'2026/10/10 08:00 ～ 2026/10/10 18:00',
          'destination':'宮崎県延岡市／サンプル会場','purpose':'研修会参加（サンプル）',
          'outbound':'自家用車・100 km','inbound':'自家用車・100 km','distance':'200 km',
          'report_content':'研修内容を確認し、校内に報告した（サンプル）。',
          'items':[{'category':'ガソリン代','description':'往復','quantity':'200','unit_price':'22','amount':4400},
                   {'category':'日当','description':'—','quantity':'—','unit_price':'—','amount':1000}],
          'total':5400,'source':'本会計（サンプル）','payment_date':'2026/11/20',
          'finalized_at':'—','finalized_by':'—',
          'order_history':[['2026/10/01 09:00','サンプル申請者','申請'],['2026/10/02 10:00','サンプル校長','承認']],
          'post_history':[['2026/10/11 09:00','サンプル申請者','提出'],['—','サンプル事務長','確認待ち']],
          'expense_history':[['2026/10/12 09:00','サンプル事務次長','保存（サンプル）']]}
    _make_pdf(buffer,data,False)
