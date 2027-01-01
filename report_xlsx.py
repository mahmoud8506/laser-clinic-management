# -*- coding: utf-8 -*-
"""تصدير التقرير Excel (.xlsx) — شيت لكل قسم مع تنسيق ورسوم."""
import io

try:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.chart import BarChart, Reference
    XLSX_OK = True
    XLSX_ERROR = ''
except Exception as _e:
    XLSX_OK = False
    XLSX_ERROR = str(_e) or type(_e).__name__


class XlsxUnavailable(Exception):
    pass


def _fmt(n):
    try:
        n = float(n or 0)
    except Exception:
        return '0'
    if abs(n - round(n)) < 0.005:
        return '{:,}'.format(int(round(n)))
    return '{:,.2f}'.format(n)


def _styles():
    head_font = Font(name='Arial', bold=True, color='8E5567', size=11)
    head_fill = PatternFill('solid', fgColor='F7E9EC')
    tot_font = Font(name='Arial', bold=True, color='8E5567', size=11)
    tot_fill = PatternFill('solid', fgColor='FBF3F5')
    thin = Side(style='thin', color='E7D9D3')
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    return head_font, head_fill, tot_font, tot_fill, border


def _sheet(wb, title, header, rows, widths, total_rows=0, money_cols=()):
    ws = wb.create_sheet(title)
    head_font, head_fill, tot_font, tot_fill, border = _styles()
    ws.sheet_view.rightToLeft = True
    for c, h in enumerate(header, 1):
        cell = ws.cell(row=1, column=c, value=h)
        cell.font = head_font
        cell.fill = head_fill
        cell.border = border
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    for r, row in enumerate(rows, 2):
        for c, v in enumerate(row, 1):
            cell = ws.cell(row=r, column=c, value=v)
            cell.border = border
            cell.font = Font(name='Arial', size=10)
            if isinstance(v, (int, float)):
                cell.alignment = Alignment(horizontal='center')
                if c in money_cols:
                    cell.number_format = '#,##0.00'
            else:
                cell.alignment = Alignment(horizontal='right')
        if total_rows and r >= len(rows) + 2 - total_rows:
            for c in range(1, len(header) + 1):
                cl = ws.cell(row=r, column=c)
                cl.font = tot_font
                cl.fill = tot_fill
    for i, wd in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = wd
    ws.freeze_panes = 'A2'
    return ws


def build(d, center_name='', currency='ج.م', day_label='', charts=None, title='تقرير آخر اليوم'):
    """يرجع بايتات xlsx."""
    if not XLSX_OK:
        raise XlsxUnavailable('مكتبة Excel مش متسطبة (%s)' % XLSX_ERROR)
    cur = currency or ''
    wb = Workbook()
    info = wb.active
    info.title = 'ملخص'
    info.sheet_view.rightToLeft = True
    info['A1'] = center_name or ''
    info['A1'].font = Font(name='Arial', bold=True, size=14, color='8E5567')
    info['A2'] = title
    info['A3'] = day_label or d.get('day', '')
    info.column_dimensions['A'].width = 34
    info.column_dimensions['B'].width = 26

    # الفلوس
    _sheet(wb, 'الفلوس', ['البند', 'القيمة', 'العملة'], [
        ['إجمالي الإيراد (بعد الخصم)', float(d['gross']), cur],
        ['المحصّل', float(d['collected']), cur],
        ['المتبقي', float(d['remaining']), cur],
        ['تكلفة المستهلكات', float(d['cost']), cur],
        ['مستحقات الأطباء', float(d['dues_day_total']), cur],
        ['المصاريف الأخرى', float(d.get('expenses_total', 0)), cur],
        ['صافي الإيراد', float(d['net_rev']), cur],
    ], [34, 16, 10], total_rows=1, money_cols=(2,))

    # الأرباح (لو التقرير تقرير أرباح)
    if d.get('cats') is not None:
        rows = [
            ['إجمالي الإيراد (جلسات + مواعيد مفتوحة)', float(d.get('total_rev', d['gross'])), cur],
            ['المحصّل', float(d['collected']), cur],
            ['المتبقي على المريضات', float(d['remaining']), cur],
            ['المستهلكات', float(d['cost']), cur],
            ['مستحقات الأطباء', float(d['dues_day_total']), cur],
            ['الصافي بعد المستحقات', float(d['net_rev']), cur],
            ['عدد الجلسات', d['sessions'], ''],
            ['عدد الخدمات', len(d.get('per_svc') or []), ''],
        ]
        _sheet(wb, 'الأرباح', ['البند', 'القيمة', 'العملة'], rows, [40, 18, 10], money_cols=(2,))
        rows = [[c['cat'] or '—', c['n'], float(c['rev']), float(c['cost']), float(c['rev'] - c['cost'])]
                for c in (d.get('cats') or [])]
        rows.append(['الإجمالي', d['sessions'], float(d['gross']), float(d['cost']), float(d['gross'] - d['cost'])])
        _sheet(wb, 'الأقسام', ['القسم', 'خدمات', 'الإيراد', 'المستهلكات', 'الصافي'], rows,
               [26, 12, 16, 16, 16], total_rows=1, money_cols=(3, 4, 5))
    if d.get('exp_cats') is not None:
        rows = [[c['cat'] or '—', c['n'], float(c['v'])] for c in (d.get('exp_cats') or [])]
        rows.append(['الإجمالي', d.get('expenses_n', 0), float(d.get('expenses_total', 0))])
        _sheet(wb, 'المصاريف', ['الفئة', 'عدد', 'المبلغ'], rows, [28, 10, 16], total_rows=1, money_cols=(3,))
    if d.get('prev'):
        pv = d['prev']
        rows = [['الإيراد', float(d['gross']), float(pv['gross']), float(d['gross'] - pv['gross'])],
                ['الجلسات', d['sessions'], pv['sessions'], d['sessions'] - pv['sessions']],
                ['المستهلكات', float(d['cost']), float(pv['cost']), float(d['cost'] - pv['cost'])],
                ['مستحقات الأطباء', float(d['dues_total']), float(pv['dues_total']), float(d['dues_total'] - pv['dues_total'])],
                ['الصافي', float(d['net_rev']), float(pv['net_rev']), float(d['net_rev'] - pv['net_rev'])]]
        _sheet(wb, 'مقارنة بالفترة السابقة', ['البند', 'الفترة', 'الفترة السابقة', 'الفرق'], rows,
               [26, 16, 16, 16], money_cols=(2, 3, 4))

    # مصادر الحجز
    _srcs = d.get('sources') or []
    if _srcs:
        rows = [[x['label'], x['n']] for x in _srcs]
        rows.append(['الإجمالي', sum(x['n'] for x in _srcs)])
        _sheet(wb, 'مصادر الحجز', ['المصدر', 'عدد الحجوزات'], rows, [30, 16], total_rows=1)

    # الجلسات لكل طبيب
    rows = [[r['dname'], r['n'], float(r['gross'])] for r in d['per_doc']]
    rows.append(['الإجمالي', d['sessions'], float(d['gross'])])
    _sheet(wb, 'الجلسات لكل طبيب', ['الطبيب', 'عدد الجلسات', 'الإيراد'], rows, [28, 14, 16],
           total_rows=1, money_cols=(3,))

    # الجلسات لكل خدمة
    rows = [[r['sname'], r['n'], float(r['gross'])] for r in d['per_svc']]
    rows.append(['الإجمالي', d['sessions'], float(d['gross'])])
    _sheet(wb, 'الجلسات لكل خدمة', ['الخدمة', 'عدد الجلسات', 'الإيراد'], rows, [30, 14, 16],
           total_rows=1, money_cols=(3,))

    # المستهلكات
    rows = [[r['name'], float(r['qty']), r['unit'], float(r['cost'])] for r in d['cons_used']]
    rows.append(['الإجمالي', '', '', float(d['cost'])])
    _sheet(wb, 'المستهلكات', ['الصنف', 'الكمية', 'الوحدة', 'التكلفة'], rows, [30, 12, 10, 14],
           total_rows=1, money_cols=(4,))

    # تنبيهات المخزون (الأصناف اللي وصلت الحد)
    _sa = d.get('stock_alert_rows') or []
    if _sa:
        rows = [[r['name'], float(r['qty']), float(r['min_qty']), r['unit'] or '', (r['last_move'] or '—')[:16]]
                for r in _sa]
    else:
        rows = [['مفيش أصناف تحت حد التنبيه', '', '', '', '']]
    _sheet(wb, 'تنبيهات المخزون', ['الصنف', 'الكمية الحالية', 'حد التنبيه', 'الوحدة', 'آخر حركة'], rows,
           [30, 16, 14, 10, 18])

    rows = [['خلص', r['name'], float(r['qty']), float(r['min_qty']), r['unit']] for r in d['stock_out']]
    rows += [['عند الحد الأدنى', r['name'], float(r['qty']), float(r['min_qty']), r['unit']] for r in d['stock_low']]
    _sheet(wb, 'المخزون', ['الحالة', 'الصنف', 'المتاح', 'الحد الأدنى', 'الوحدة'], rows,
           [16, 30, 12, 14, 10])

    # المستحقات
    mm = {x['name']: x['due'] for x in d.get('dues_month', [])}
    rows = [[r['name'], float(r['due']), float(mm.get(r['name'], 0)), r['method']] for r in d['dues_day']]
    rows.append(['الإجمالي', float(d['dues_day_total']), float(d['dues_total']), ''])
    _sheet(wb, 'مستحقات الأطباء', ['الطبيب', 'مستحق اليوم', 'مستحق الشهر', 'طريقة الحساب'], rows,
           [28, 16, 16, 20], total_rows=1, money_cols=(2, 3))

    # الأداء
    rows = [[p['name'], p['sessions'], float(p['gross']), p['noshow'], p['rating'] or '—'] for p in d['perf']]
    _sheet(wb, 'أداء الأطباء', ['الطبيب', 'جلسات', 'الإيراد', 'مجتش', 'التقييم'], rows,
           [28, 12, 16, 10, 12], money_cols=(3,))

    # مواعيد بكرة
    rows = [[r['time'], r['pname'], r['sname'], r['dname'], 'مؤكد' if r['confirmed'] else 'غير مؤكد']
            for r in d['tmr_rows']]
    _sheet(wb, 'مواعيد بكرة', ['الوقت', 'المريضة', 'الخدمة', 'الطبيب', 'الحالة'], rows, [10, 26, 26, 24, 12])

    # التقييمات
    rows = [[r['created_at'][:10], r['pname'], r['r_session'], r['r_staff'], r['r_place'], r['r_treatment'],
             round((r['r_session'] + r['r_staff'] + r['r_place'] + r['r_treatment']) / 4.0, 2), r['note'] or '']
            for r in d['ratings']]
    _sheet(wb, 'التقييمات', ['التاريخ', 'المريضة', 'جلسة', 'طاقم', 'مكان', 'معاملة', 'المتوسط', 'ملاحظة'],
           rows, [12, 26, 9, 9, 9, 10, 10, 34])

    # الإحصائيات
    rows = [
        ['متوسط قيمة الجلسة', float(d.get('avg_ticket', 0)), cur],
        ['أكتر ساعة', (str(d.get('busiest') or '') + ':00') if d.get('busiest') else '—', ''],
        ['عدد جلسات أكتر ساعة', d.get('busiest_n', 0), ''],
        ['أعلى خدمة', d['top_service']['sname'] if d.get('top_service') else '—',
         '%s جلسة' % (d['top_service']['n'] if d.get('top_service') else 0)],
        ['أعلى طبيبة', d['top_doc']['dname'] if d.get('top_doc') else '—',
         '%s جلسة' % (d['top_doc']['n'] if d.get('top_doc') else 0)],
        ['متوسط التقييم', float(d['avg_rating']), 'من 5'],
    ]
    for wk in (d.get('week') or []):
        rows.append(['إيراد %s (%s)' % (wk['label'], wk['iso']), float(wk['rev']),
                     '%d جلسة · مجتش %d · إلغاء %d' % (wk['n'], wk['no_show'], wk['cancelled'])])
    _sheet(wb, 'إحصائيات', ['البند', 'القيمة', 'تفاصيل'], rows, [30, 18, 34], money_cols=(2,))

    # الرسوم: شيت واحد بس لكل ملف — رسوم أعمدة أصلية من Excel (شيت «رسوم»)
    # بدل ما نعمل شيت «الرسوم» بصور جانب شيت «رسوم»، كان بيطلع شيتين لنفس الحاجة.
    try:
        _charts_sheet(wb, d, cur)
    except Exception:
        pass
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def _charts_sheet(wb, d, cur):
    """شيت رسوم أعمدة: الإيراد اليومي + الجلسات + الإيراد حسب القسم."""
    days = d.get('days') or []
    cats = []
    for _c in (d.get('cats') or []):
        try:
            _r = dict(_c)
        except Exception:
            continue
        if (_r.get('rev') or 0) > 0:
            cats.append(_r)
    cats = cats[:8]
    if not days and not cats:
        return
    ws = wb.create_sheet('رسوم')
    ws.sheet_view.rightToLeft = True
    ws['A1'] = 'رسوم الفترة'
    ws['A1'].font = Font(bold=True, size=13, color='8E5567')
    row = 3
    if days:
        ws.cell(row=row, column=1, value='التاريخ').font = Font(bold=True)
        ws.cell(row=row, column=2, value='الإيراد').font = Font(bold=True)
        ws.cell(row=row, column=3, value='عدد الجلسات').font = Font(bold=True)
        r0 = row + 1
        for x in days:
            ws.cell(row=r0, column=1, value=x['label'])
            ws.cell(row=r0, column=2, value=float(x['rev'] or 0))
            ws.cell(row=r0, column=3, value=int(x['n'] or 0))
            r0 += 1
        ch = BarChart()
        ch.type = 'col'
        ch.title = 'الإيراد اليومي (%s)' % (cur or '')
        ch.height, ch.width = 8, 18
        ch.add_data(Reference(ws, min_col=2, min_row=row, max_row=r0 - 1), titles_from_data=True)
        ch.set_categories(Reference(ws, min_col=1, min_row=row + 1, max_row=r0 - 1))
        ws.add_chart(ch, 'E3')
        ch2 = BarChart()
        ch2.type = 'col'
        ch2.title = 'عدد الجلسات في اليوم'
        ch2.height, ch2.width = 8, 18
        ch2.add_data(Reference(ws, min_col=3, min_row=row, max_row=r0 - 1), titles_from_data=True)
        ch2.set_categories(Reference(ws, min_col=1, min_row=row + 1, max_row=r0 - 1))
        ws.add_chart(ch2, 'E22')
        row = r0 + 2
    if cats:
        ws.cell(row=row, column=1, value='القسم').font = Font(bold=True)
        ws.cell(row=row, column=2, value='الإيراد').font = Font(bold=True)
        r0 = row + 1
        for c in cats:
            ws.cell(row=r0, column=1, value=c.get('cat') or 'بدون قسم')
            ws.cell(row=r0, column=2, value=float(c.get('rev') or 0))
            r0 += 1
        ch3 = BarChart()
        ch3.type = 'col'
        ch3.title = 'الإيراد حسب القسم'
        ch3.height, ch3.width = 8, 18
        ch3.add_data(Reference(ws, min_col=2, min_row=row, max_row=r0 - 1), titles_from_data=True)
        ch3.set_categories(Reference(ws, min_col=1, min_row=row + 1, max_row=r0 - 1))
        ws.add_chart(ch3, 'E41')
    ws.column_dimensions['A'].width = 16
    ws.column_dimensions['B'].width = 14
    ws.column_dimensions['C'].width = 12


def _book():
    if not XLSX_OK:
        raise XlsxUnavailable(XLSX_ERROR)
    wb = Workbook()
    wb.remove(wb.active)
    return wb


def _save(wb):
    bio = io.BytesIO()
    wb.save(bio)
    return bio.getvalue()


def salaries_xlsx(rows, month_label='', center=''):
    """جدول مرتبات كل الموظفين."""
    wb = _book()
    data = [[r['name'], r['salary'], r['day'], r['days'], r['late'], r['adv'], r['ded'], r['net']] for r in rows]
    if data:
        tot = ['الإجمالي', sum(r['salary'] for r in rows), '', '', '',
               sum(r['adv'] for r in rows), sum(r['ded'] for r in rows), sum(r['net'] for r in rows)]
        data.append(tot)
    _sheet(wb, 'المرتبات', ['الموظف', 'المرتب', 'يوم الاستلام', 'أيام الحضور', 'تأخير (دقيقة)',
                            'سلف', 'خصومات', 'الصافي'], data,
           [22, 12, 12, 12, 14, 12, 12, 12], total_rows=1, money_cols=(2, 6, 7, 8))
    if center:
        ws = wb.create_sheet('بيانات', 0)
        ws.sheet_view.rightToLeft = True
        ws['A1'] = center
        ws['A2'] = 'المرتبات — %s' % month_label
    return _save(wb)


def payslip_xlsx(d, center=''):
    """كشف مرتب موظف واحد."""
    wb = _book()
    rows = [['المرتب الأساسي', d.get('salary', 0)],
            ['أيام الحضور', d.get('days', 0)],
            ['دقايق التأخير', d.get('late', 0)],
            ['إجازات/أذونات', d.get('leaves', 0)],
            ['سلف', d.get('adv', 0)],
            ['خصومات', d.get('ded', 0)],
            ['الصافي', d.get('net', 0)]]
    _sheet(wb, 'كشف المرتب', ['البند', 'القيمة'], rows, [26, 16], money_cols=(2,))
    ws = wb.create_sheet('بيانات', 0)
    ws.sheet_view.rightToLeft = True
    ws['A1'] = center or ''
    ws['A2'] = '%s — %s' % (d.get('name', ''), d.get('month', ''))
    return _save(wb)

def grid_xlsx(title, header, rows, center='', widths=None, money_cols=()):
    """شيت عام: عنوان + هيدر + صفوف (بيتستخدم لشبكة حضور الموظفين وغيرها)."""
    wb = _book()
    _sheet(wb, title[:28], header, rows, widths or [14] * len(header),
           money_cols=money_cols)
    if center:
        ws = wb.create_sheet('بيانات', 0)
        ws.sheet_view.rightToLeft = True
        ws['A1'] = center
        ws['A2'] = title
    return _save(wb)
