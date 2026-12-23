"""Google sign-in: opens the page and takes the code from the clipboard as soon as you click Copy there."""
import re, sys, time, tkinter, webbrowser
from colab_cli import auth

CODE = re.compile(r"4/[\w-]{40,200}")
COLAB = "https://www.googleapis.com/auth/colaboratory"


def clipboard(tk):
    try:
        return tk.clipboard_get().strip()
    except tkinter.TclError:  # empty, or not text
        return ""


def sign_in(client_config):
    tk = tkinter.Tk()
    tk.withdraw()
    seen = {clipboard(tk)}  # an old code does not count
    end = time.time() + 1200
    while True:
        flow = auth.InstalledAppFlow.from_client_config(client_config, auth.PUBLIC_SCOPES)
        flow.redirect_uri = auth.REMOTE_REDIRECT_URI
        url, _ = flow.authorization_url(prompt="consent", token_usage="remote")
        webbrowser.open(url)
        print("@@signin", flush=True)
        while True:
            if time.time() > end:
                sys.exit("No sign-in within 20 minutes.")
            time.sleep(0.5)
            code = clipboard(tk)
            if code in seen or not CODE.fullmatch(code):
                continue
            seen.add(code)
            flow.oauth2session.scope = None
            try:
                token = flow.fetch_token(code=code)
            except Exception as e:
                print(f"This code does not belong to the last page ({type(e).__name__}).", flush=True)
                continue
            scopes = token.get("scope") or []
            if COLAB not in (scopes.split() if isinstance(scopes, str) else scopes):
                print("@@noscope", flush=True)
                break
            flow.oauth2session.scope = scopes
            return flow.credentials


if __name__ == "__main__":
    auth._run_remote_flow = sign_in
    auth.get_credentials()
