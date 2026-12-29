"""Janela do Windows para escolher arquivo ou pasta. Roda à parte e escreve o caminho."""

import sys
import tkinter
from tkinter import filedialog

KINDS = {
    "video": ("Escolha o vídeo", ("Vídeos", "*.mp4 *.mov *.mkv *.avi *.webm *.m4v *.mts")),
    "credential": ("Escolha o arquivo baixado do Google", ("Credencial", "*.json")),
    "folder": ("Escolha onde guardar a cópia de segurança", ("", "")),
}

if __name__ == "__main__":
    title, kind = KINDS[sys.argv[1]]
    root = tkinter.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    if sys.argv[1] == "folder":
        path = filedialog.askdirectory(title=title, mustexist=True)
    else:
        path = filedialog.askopenfilename(title=title, filetypes=[kind, ("Todos", "*.*")])
    sys.stdout.buffer.write(str(path or "").encode("utf-8"))
