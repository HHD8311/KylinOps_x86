# -*- coding: utf-8 -*-
"""线性图标库：全部用 QPainter 在 24x24 坐标系里画，不依赖 QtSvg / 外部图标文件。"""

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QBrush, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap


def _arc(p, x, y, w, h, start, span):
    p.drawArc(QRectF(x, y, w, h), int(start * 16), int(span * 16))


def _line(p, x1, y1, x2, y2):
    p.drawLine(QPointF(x1, y1), QPointF(x2, y2))


def _poly(p, pts):
    p.drawPolyline(*pts)


def _round_rect(p, x, y, w, h, r):
    p.drawRoundedRect(QRectF(x, y, w, h), r, r)


# ---------------------------------------------------------------- 图标绘制
def i_home(p):
    path = QPainterPath()
    path.moveTo(3.5, 10.5)
    path.lineTo(12, 3.6)
    path.lineTo(20.5, 10.5)
    path.lineTo(20.5, 19.5)
    path.lineTo(14.5, 19.5)
    path.lineTo(14.5, 13.5)
    path.lineTo(9.5, 13.5)
    path.lineTo(9.5, 19.5)
    path.lineTo(3.5, 19.5)
    path.closeSubpath()
    p.drawPath(path)


def i_share(p):
    _round_rect(p, 3, 6.5, 18, 13.5, 2.4)
    _line(p, 3, 10.5, 21, 10.5)
    _poly(p, [QPointF(9.5, 16.6), QPointF(12, 14.1), QPointF(14.5, 16.6)])
    _line(p, 12, 14.1, 12, 19.2)


def i_chat(p):
    path = QPainterPath()
    path.addRoundedRect(QRectF(3, 4.2, 18, 13.2), 3, 3)
    p.drawPath(path)
    _poly(p, [QPointF(8, 17.4), QPointF(7.2, 20.4), QPointF(11.4, 17.6)])
    for x in (8.4, 12, 15.6):
        p.drawEllipse(QPointF(x, 10.8), 0.85, 0.85)


def i_scan(p):
    _line(p, 3.5, 8.5, 3.5, 5.2)
    _line(p, 3.5, 5.2, 6.8, 5.2)
    _line(p, 17.2, 5.2, 20.5, 5.2)
    _line(p, 20.5, 5.2, 20.5, 8.5)
    _line(p, 3.5, 15.5, 3.5, 18.8)
    _line(p, 3.5, 18.8, 6.8, 18.8)
    _line(p, 17.2, 18.8, 20.5, 18.8)
    _line(p, 20.5, 18.8, 20.5, 15.5)
    _line(p, 4.2, 12, 19.8, 12)


def i_printer(p):
    _round_rect(p, 7, 3.2, 10, 5, 1.4)
    _round_rect(p, 3.2, 8.2, 17.6, 7.6, 2.2)
    _round_rect(p, 7, 13.4, 10, 7.4, 1.2)
    _line(p, 8.6, 16.4, 15.4, 16.4)
    _line(p, 8.6, 18.4, 15.4, 18.4)


def i_usb(p):
    _line(p, 12, 3.4, 12, 16.6)
    p.drawEllipse(QPointF(12, 18.9), 2.1, 2.1)
    path = QPainterPath()
    path.moveTo(12, 8.4)
    path.lineTo(8.6, 11.2)
    path.lineTo(8.6, 12.6)
    p.drawPath(path)
    p.drawRect(QRectF(7.2, 12.6, 2.8, 2.8))
    path2 = QPainterPath()
    path2.moveTo(12, 11.2)
    path2.lineTo(15.4, 8.4)
    p.drawPath(path2)
    p.drawEllipse(QPointF(15.8, 7.6), 1.5, 1.5)


def i_network(p):
    p.drawEllipse(QPointF(12, 12), 8.6, 8.6)
    _line(p, 12, 3.4, 12, 20.6)
    _line(p, 3.7, 12, 20.3, 12)
    _arc(p, 6.4, 3.4, 11.2, 17.2, 90, -180)
    _arc(p, 6.4, 3.4, 11.2, 17.2, 90, 180)


def i_log(p):
    path = QPainterPath()
    path.moveTo(5.5, 3.4)
    path.lineTo(14.4, 3.4)
    path.lineTo(18.6, 7.6)
    path.lineTo(18.6, 20.6)
    path.lineTo(5.5, 20.6)
    path.closeSubpath()
    p.drawPath(path)
    _line(p, 14.2, 3.6, 14.2, 7.8)
    _line(p, 14.2, 7.8, 18.4, 7.8)
    for y in (11.6, 14.4, 17.2):
        _line(p, 8.4, y, 15.2, y)


def i_wrench(p):
    _arc(p, 11.6, 3.4, 8.4, 8.4, -40, 265)
    _line(p, 14.0, 10.2, 5.0, 19.4)
    p.drawEllipse(QPointF(5.0, 19.4), 1.1, 1.1)


def i_chip(p):
    _round_rect(p, 6.4, 6.4, 11.2, 11.2, 2)
    _round_rect(p, 10, 10, 4, 4, 0.8)
    for v in (9.2, 12, 14.8):
        _line(p, v, 2.8, v, 6.2)
        _line(p, v, 17.8, v, 21.2)
        _line(p, 2.8, v, 6.2, v)
        _line(p, 17.8, v, 21.2, v)


def i_folder(p):
    path = QPainterPath()
    path.moveTo(3.2, 7.2)
    path.lineTo(9.4, 7.2)
    path.lineTo(11.4, 9.6)
    path.lineTo(20.8, 9.6)
    path.lineTo(20.8, 18.4)
    path.lineTo(3.2, 18.4)
    path.closeSubpath()
    p.drawPath(path)
    _line(p, 3.2, 12.2, 20.8, 12.2)


def i_puzzle(p):
    path = QPainterPath()
    path.addRoundedRect(QRectF(3.6, 3.6, 7.4, 7.4), 1.2, 1.2)
    path.addRoundedRect(QRectF(13, 3.6, 7.4, 7.4), 1.2, 1.2)
    path.addRoundedRect(QRectF(3.6, 13, 7.4, 7.4), 1.2, 1.2)
    p.drawPath(path)
    path2 = QPainterPath()
    path2.moveTo(16.7, 12.6)
    path2.lineTo(16.7, 15.1)
    path2.lineTo(19.9, 15.1)
    path2.lineTo(19.9, 20.4)
    path2.lineTo(13.5, 20.4)
    path2.lineTo(13.5, 15.1)
    path2.lineTo(16.7, 15.1)
    p.drawPath(path2)


def i_sliders(p):
    for y, cx in ((6.8, 15.2), (12.0, 9.0), (17.2, 16.4)):
        _line(p, 3.6, y, 20.4, y)
        p.drawEllipse(QPointF(cx, y), 2.3, 2.3)


def i_shield(p):
    path = QPainterPath()
    path.moveTo(12, 3.2)
    path.lineTo(19.6, 6)
    path.lineTo(19.6, 12.2)
    path.cubicTo(19.6, 17.2, 16, 20, 12, 21)
    path.cubicTo(8, 20, 4.4, 17.2, 4.4, 12.2)
    path.lineTo(4.4, 6)
    path.closeSubpath()
    p.drawPath(path)
    _poly(p, [QPointF(8.9, 12), QPointF(11.2, 14.4), QPointF(15.4, 9.8)])


def i_clock(p):
    p.drawEllipse(QPointF(12, 12), 8.6, 8.6)
    _poly(p, [QPointF(12, 7.2), QPointF(12, 12.2), QPointF(15.6, 14.4)])


def i_list(p):
    _round_rect(p, 4.4, 3.6, 15.2, 17, 2)
    for y, ln in ((8.2, 9.6), (12, 7.2), (15.8, 10.4)):
        p.drawEllipse(QPointF(7.6, y), 0.9, 0.9)
        _line(p, 10.2, y, 10.2 + ln, y)


def i_box(p):
    path = QPainterPath()
    path.moveTo(3.6, 8.4)
    path.lineTo(12, 4)
    path.lineTo(20.4, 8.4)
    path.lineTo(20.4, 16.4)
    path.lineTo(12, 20.8)
    path.lineTo(3.6, 16.4)
    path.closeSubpath()
    p.drawPath(path)
    _line(p, 3.6, 8.4, 12, 12.6)
    _line(p, 20.4, 8.4, 12, 12.6)
    _line(p, 12, 12.6, 12, 20.8)


def i_gear(p):
    p.save()
    p.translate(12, 12)
    for i in range(8):
        p.rotate(45)
        _line(p, 0, -6.2, 0, -8.8)
    p.restore()
    p.drawEllipse(QPointF(12, 12), 5.4, 5.4)
    p.drawEllipse(QPointF(12, 12), 2.1, 2.1)


def i_search(p):
    p.drawEllipse(QPointF(10.6, 10.6), 6.4, 6.4)
    _line(p, 15.4, 15.4, 20.4, 20.4)


def i_moon(p):
    path = QPainterPath()
    path.moveTo(15.6, 3.6)
    path.cubicTo(9.2, 5.2, 7.4, 13.4, 12, 17.4)
    path.cubicTo(14.4, 19.4, 17.6, 19.4, 20, 17.6)
    path.cubicTo(14.6, 20.6, 6.2, 18.2, 5.2, 11.6)
    path.cubicTo(4.6, 7.4, 8.6, 3.6, 15.6, 3.6)
    p.drawPath(path)


def i_sun(p):
    p.drawEllipse(QPointF(12, 12), 4.4, 4.4)
    for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0), (-0.7, -0.7), (0.7, 0.7), (-0.7, 0.7), (0.7, -0.7)):
        _line(p, 12 + dx * 7.2, 12 + dy * 7.2, 12 + dx * 9.4, 12 + dy * 9.4)


def i_min(p):
    _line(p, 5.5, 12, 18.5, 12)


def i_max(p):
    _round_rect(p, 6, 6, 12, 12, 1.6)


def i_restore(p):
    _round_rect(p, 4.6, 8.2, 11, 11, 1.4)
    _poly(p, [QPointF(8.6, 8.2), QPointF(8.6, 4.8), QPointF(19.4, 4.8), QPointF(19.4, 15.4), QPointF(15.6, 15.4)])


def i_close(p):
    _line(p, 6.2, 6.2, 17.8, 17.8)
    _line(p, 17.8, 6.2, 6.2, 17.8)


def i_star(p):
    path = QPainterPath()
    pts = []
    import math
    for k in range(10):
        r = 7.6 if k % 2 == 0 else 3.4
        a = -math.pi / 2 + k * math.pi / 5
        pts.append(QPointF(12 + r * math.cos(a), 12.4 + r * math.sin(a)))
    path.moveTo(pts[0])
    for pt in pts[1:]:
        path.lineTo(pt)
    path.closeSubpath()
    p.drawPath(path)


def i_star_fill(p):
    path = QPainterPath()
    pts = []
    import math
    for k in range(10):
        r = 7.6 if k % 2 == 0 else 3.4
        a = -math.pi / 2 + k * math.pi / 5
        pts.append(QPointF(12 + r * math.cos(a), 12.4 + r * math.sin(a)))
    path.moveTo(pts[0])
    for pt in pts[1:]:
        path.lineTo(pt)
    path.closeSubpath()
    p.fillPath(path, p.pen().color())


def i_refresh(p):
    _arc(p, 4.4, 4.4, 15.2, 15.2, 40, 280)
    _poly(p, [QPointF(19.4, 3.4), QPointF(19.6, 8.4), QPointF(14.8, 8.2)])


def i_plus(p):
    _line(p, 12, 5.6, 12, 18.4)
    _line(p, 5.6, 12, 18.4, 12)


def i_trash(p):
    _line(p, 4.4, 6.8, 19.6, 6.8)
    _line(p, 9.4, 6.8, 9.8, 3.8)
    _line(p, 14.6, 6.8, 14.2, 3.8)
    path = QPainterPath()
    path.moveTo(6.4, 6.8)
    path.lineTo(7.6, 20.4)
    path.lineTo(16.4, 20.4)
    path.lineTo(17.6, 6.8)
    p.drawPath(path)
    _line(p, 10.6, 10.6, 10.9, 16.8)
    _line(p, 13.4, 10.6, 13.1, 16.8)


def i_pencil(p):
    path = QPainterPath()
    path.moveTo(4, 20)
    path.lineTo(5, 15.6)
    path.lineTo(15.8, 4.8)
    path.lineTo(19.2, 8.2)
    path.lineTo(8.4, 19)
    path.closeSubpath()
    p.drawPath(path)
    _line(p, 14.2, 6.4, 17.6, 9.8)


def i_open(p):
    path = QPainterPath()
    path.moveTo(13.4, 4.6)
    path.lineTo(19.4, 4.6)
    path.lineTo(19.4, 10.6)
    p.drawPath(path)
    _line(p, 19.4, 4.6, 11.4, 12.6)
    path2 = QPainterPath()
    path2.moveTo(17.4, 14.4)
    path2.lineTo(17.4, 19.4)
    path2.lineTo(4.6, 19.4)
    path2.lineTo(4.6, 6.6)
    path2.lineTo(9.6, 6.6)
    p.drawPath(path2)


def i_users(p):
    p.drawEllipse(QPointF(9.4, 8.4), 3.4, 3.4)
    _arc(p, 3.4, 13, 12, 9.6, 0, -180)
    p.drawEllipse(QPointF(16.6, 8.8), 2.6, 2.6)
    _arc(p, 12.4, 13.2, 8.4, 8.4, 0, -160)


def i_plug(p):
    _line(p, 9, 3.4, 9, 7.4)
    _line(p, 15, 3.4, 15, 7.4)
    path = QPainterPath()
    path.moveTo(5.6, 7.4)
    path.lineTo(18.4, 7.4)
    path.lineTo(18.4, 11.4)
    path.cubicTo(18.4, 14.8, 15.6, 17, 12, 17)
    path.cubicTo(8.4, 17, 5.6, 14.8, 5.6, 11.4)
    path.closeSubpath()
    p.drawPath(path)
    _line(p, 12, 17, 12, 21)


def i_monitor(p):
    _round_rect(p, 3.2, 4.4, 17.6, 12, 1.6)
    _line(p, 9, 20, 15, 20)
    _line(p, 12, 16.4, 12, 20)


def i_heart(p):
    path = QPainterPath()
    path.moveTo(12, 20)
    path.cubicTo(3.2, 14.4, 3.6, 6.6, 8.2, 5.4)
    path.cubicTo(10.4, 4.8, 12, 6.4, 12, 8)
    path.cubicTo(12, 6.4, 13.6, 4.8, 15.8, 5.4)
    path.cubicTo(20.4, 6.6, 20.8, 14.4, 12, 20)
    p.drawPath(path)


def i_download(p):
    _line(p, 12, 3.6, 12, 15.4)
    _poly(p, [QPointF(7.4, 11), QPointF(12, 15.6), QPointF(16.6, 11)])
    path = QPainterPath()
    path.moveTo(4.4, 16.4)
    path.lineTo(4.4, 20.2)
    path.lineTo(19.6, 20.2)
    path.lineTo(19.6, 16.4)
    p.drawPath(path)


def i_check(p):
    _poly(p, [QPointF(4.8, 12.6), QPointF(9.8, 17.6), QPointF(19.4, 6.6)])


def i_warning(p):
    path = QPainterPath()
    path.moveTo(12, 3.6)
    path.lineTo(21, 19.6)
    path.lineTo(3, 19.6)
    path.closeSubpath()
    p.drawPath(path)
    _line(p, 12, 9, 12, 14)
    p.drawEllipse(QPointF(12, 16.9), 0.9, 0.9)


ICONS = {
    'home': i_home, 'share': i_share, 'chat': i_chat, 'scan': i_scan, 'printer': i_printer,
    'usb': i_usb, 'network': i_network, 'log': i_log, 'wrench': i_wrench, 'chip': i_chip,
    'folder': i_folder, 'puzzle': i_puzzle, 'sliders': i_sliders, 'shield': i_shield,
    'clock': i_clock, 'list': i_list, 'box': i_box, 'gear': i_gear, 'search': i_search,
    'moon': i_moon, 'sun': i_sun, 'min': i_min, 'max': i_max, 'restore': i_restore,
    'close': i_close, 'star': i_star, 'star_fill': i_star_fill, 'refresh': i_refresh,
    'plus': i_plus, 'trash': i_trash, 'pencil': i_pencil, 'open': i_open, 'users': i_users,
    'plug': i_plug, 'monitor': i_monitor, 'heart': i_heart, 'download': i_download,
    'check': i_check, 'warning': i_warning,
}


def pixmap(name, color='#7A828C', size=20, width=1.7):
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    pen = QPen(QColor(color))
    pen.setWidthF(width * size / 24.0)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    p.scale(size / 24.0, size / 24.0)
    fn = ICONS.get(name)
    if fn:
        fn(p)
    p.end()
    return pm


def icon(name, color='#7A828C', size=20, width=1.7):
    return QIcon(pixmap(name, color, size, width))
