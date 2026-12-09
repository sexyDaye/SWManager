"""2026-12-03 관리자 스크롤 버벅임 개선(설계 12 '2026-12-03 스크롤 버벅임 개선', 사용자 "스크롤 내려 보면 렉 걸리는 것처럼 버벅").

원인(측정 `qa-native/manager-scroll-20261203/`):
- 관리자 프로세스는 작업 스레드가 많아(39개, CPU 약 2코어) 화면 스레드가 파이썬을 실행하려면 GIL을 기다려야 함. tkinter
  mainloop는 Tk 이벤트 하나를 처리할 때마다 GIL을 다시 잡고, 파이썬 콜백(휠·<Configure>·스크롤바 set·차트 마우스 오버·
  버튼 밝아짐)도 하나하나 GIL을 잡음. 스크롤 한 칸이면 안쪽 위젯마다 다시 그리기 메시지가 오고 콜백이 5~6개 → 파이썬 스레드
  2개가 바쁜 흉내에서 휠 10칸 1.5 s.
- 휠 값이 120보다 작으면(정밀 터치패드·부드러운 휠) `int(-delta/120) = 0`이라 버려짐 → 안 움직이다 한 번에 튐.

해결: 스크롤 경로 전체를 Tcl 안에서만 처리(파이썬 콜백 0개).
- 휠: 값을 쌓아 두었다가(작은 값도 버리지 않음) idle 때 한 번에 픽셀 단위로 이동(한 칸 = 보이는 높이의 1/10, 최소 40 px —
  예전과 같은 보폭). 이동 직후 `update`로 밀린 다시 그리기 메시지를 같은 Tcl 호출 안에서 처리(중첩 방지 깃발).
- 스크롤 영역(scrollregion)·스크롤바 연결도 Tcl 명령 문자열로.
- 스크롤 중(마지막 휠 뒤 0.3 s)에는 차트 마우스 오버 툴팁을 그리지 않고 지움(내용이 커서 밑으로 지나가며 생기는 가짜
  마우스 이동 때문). 버튼 밝아짐도 Tcl로.
"""

TCL = r'''
set ::swScrollAt 0
proc ::swScrollWheel {c page d} {
    if {![winfo exists $c] || ![winfo ismapped $page]} return
    set ::swScrollAt [clock milliseconds]
    foreach w [array names ::swHover] {
        if {[winfo exists $w]} {$w delete hover} else {unset ::swHover($w)}
    }
    if {![info exists ::swScrollAcc($c)]} {set ::swScrollAcc($c) 0.0}
    set step [expr {max(40.0, [winfo height $c] / 10.0)}]
    set ::swScrollAcc($c) [expr {$::swScrollAcc($c) - $d / 120.0 * $step}]
    if {![info exists ::swScrollJob($c)]} {
        set ::swScrollJob($c) [after idle [list ::swScrollApply $c]]
    }
}
proc ::swScrollApply {c} {
    unset -nocomplain ::swScrollJob($c)
    if {![winfo exists $c]} return
    set px [expr {int($::swScrollAcc($c))}]
    if {$px == 0} return
    set ::swScrollAcc($c) [expr {$::swScrollAcc($c) - $px}]
    set sr [$c cget -scrollregion]
    if {[llength $sr] != 4} return
    set h [expr {double([lindex $sr 3] - [lindex $sr 1])}]
    if {$h <= 0} return
    $c yview moveto [expr {([lindex [$c yview] 0] * $h + $px) / $h}]
    if {![info exists ::swScrollDraining]} {
        set ::swScrollDraining 1
        catch {update}
        unset -nocomplain ::swScrollDraining
    }
}
proc ::swScrollQuiet {} {
    expr {[clock milliseconds] - $::swScrollAt > 300}
}
'''


def _install(root):
    if not root.tk.call('info', 'procs', '::swScrollWheel'):
        root.tk.eval(TCL)


def attach(root, canvas, page, body, bar):
    """canvas 안에 body(create_window)를 넣은 세로 스크롤 화면. page가 보일 때만 휠로 움직임."""
    _install(root)
    c = str(canvas)
    canvas.configure(yscrollcommand=str(bar) + ' set')
    bar.configure(command=c + ' yview')
    root.tk.call('bind', str(body), '<Configure>', '+%s configure -scrollregion [%s bbox all]' % (c, c))
    root.tk.call('bind', 'all', '<MouseWheel>', '+::swScrollWheel %s %s %%D' % (c, str(page)))


def hover_chart(widget, callback):
    """차트 캔버스 마우스 오버: 스크롤 중이 아닐 때만 callback(x, y). 떠나면 툴팁(tag 'hover') 지움 — 모두 Tcl에서 거름."""
    _install(widget)
    w = str(widget)
    widget.tk.call('set', '::swHover(%s)' % w, 1)
    cmd = widget.register(lambda x, y: callback(int(float(x)), int(float(y))))
    widget.tk.call('bind', w, '<Motion>', 'if {[::swScrollQuiet]} {%s %%x %%y}' % cmd)
    widget.tk.call('bind', w, '<Leave>', '%W delete hover')


def hover_button(button, base, hover):
    """버튼에 마우스를 올리면 hover 색, 떠나면 base 색(비활성은 그대로) — Tcl에서만."""
    _install(button)
    b = str(button)
    button.tk.call('set', '::swBtnBase(%s)' % b, base)
    button.tk.call('set', '::swBtnHover(%s)' % b, hover)
    button.tk.call('bind', b, '<Enter>',
                   '+if {[%W cget -state] ne "disabled" && [info exists ::swBtnHover(%W)]} {%W configure -bg $::swBtnHover(%W)}')
    button.tk.call('bind', b, '<Leave>', '+if {[info exists ::swBtnBase(%W)]} {%W configure -bg $::swBtnBase(%W)}')
    button.tk.call('bind', b, '<Destroy>', '+unset -nocomplain ::swBtnBase(%W) ::swBtnHover(%W)')
