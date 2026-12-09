"""Run on the user's desktop to store OAuth credentials in Windows Vault."""
import json
import os
from pathlib import Path
import tkinter as tk
from tkinter import simpledialog, messagebox
from swmanager.notify import Kakao, SERVICE, vault, ApiError


def main():
    base = Path(__file__).resolve().parent
    os.chdir(base)
    config_path = base / 'manager-config.json'
    config = json.loads(config_path.read_text(encoding='utf-8'))
    root = tk.Tk()
    root.withdraw()
    root.attributes('-topmost', True)
    stage = 'Windows 자격 증명 확인'
    try:
        secure = vault()
        if not secure.get_password(SERVICE, 'client_secret'):
            try:
                clipboard = root.clipboard_get().strip()
            except tk.TclError:
                clipboard = ''
            if len(clipboard) != 32 or not clipboard.isalnum() or clipboard == config['kakao']['client_id']:
                clipboard = ''
            secret = simpledialog.askstring(
                '카카오톡 연결',
                '카카오 로그인 클라이언트 시크릿을 붙여넣으세요.\n'
                'Windows 자격 증명 보관함에만 저장됩니다.',
                show='*', initialvalue=clipboard, parent=root)
            if not secret:
                return
            secure.set_password(SERVICE, 'client_secret', secret.strip())
            secret = None
        messagebox.showinfo('카카오톡 연결',
                            '브라우저에서 카카오 로그인 및 메시지 전송 동의를 완료하세요.\n'
                            '완료하면 연결 테스트 메시지를 나에게 전송합니다.', parent=root)
        kakao = Kakao(config['kakao'])
        stage = '카카오 로그인·토큰 발급'
        kakao.login()
        stage = '카카오톡 테스트 메시지 전송'
        kakao.send('[서머너즈 관리자] MuMu 2계정 연결 테스트입니다.')
        stage = '설정 저장'
        config['kakao']['enabled'] = True
        temp_path = config_path.with_suffix('.json.tmp')
        temp_path.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding='utf-8')
        temp_path.replace(config_path)
        messagebox.showinfo('연결 완료',
                            '카카오톡 API 전송에 성공했습니다.\n'
                            '휴대폰의 나와의 채팅을 확인하세요.\n'
                            '관리 프로그램은 run.bat로 실행하세요.', parent=root)
    except Exception as exc:
        report = {'stage': stage, 'type': type(exc).__name__}
        if isinstance(exc, ApiError):
            report.update(http_status=exc.status, kakao_code=exc.code,
                          detail=exc.detail, required_scopes=exc.required_scopes)
        report_path = base / 'data' / 'kakao-connection-error.json'
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        messagebox.showerror('연결 실패',
                             f'실패 단계: {stage}\n{type(exc).__name__}: {exc}\n'
                             '설정은 활성화하지 않았습니다.\n상세 원인은 진단 파일에 저장했습니다.', parent=root)
    finally:
        root.destroy()


if __name__ == '__main__':
    main()
