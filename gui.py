# -*- coding: utf-8 -*-
"""
철권 녹화 분할기 GUI

영상 파일을 선택하고 [분석]을 누르면 게임(또는 라운드) 목록이 표로 나오고,
[클립 자르기]를 누르면 clips/ 폴더에 파일별로 저장된다.

사용법:
    python gui.py

의존성: opencv-python, imageio-ffmpeg (GUI 자체는 내장 tkinter)
"""

import os
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import cut_games
import detect
import detect_hud


def fmt_ts(sec):
    return detect.fmt_ts(sec)


def main():
    root = tk.Tk()
    root.title("철권 녹화 분할기")
    root.geometry("820x560")

    # ----- 상단: 파일 선택 + 옵션
    top = ttk.Frame(root, padding=8)
    top.pack(fill="x")

    video_var = tk.StringVar()

    def pick_file():
        path = filedialog.askopenfilename(
            title="녹화 영상 선택",
            filetypes=[("동영상", "*.mp4 *.mkv *.avi *.mov *.webm"), ("모든 파일", "*.*")])
        if path:
            video_var.set(path)
            status_var.set("영상 선택됨 — [분석]을 누르세요")

    ttk.Button(top, text="영상 선택...", command=pick_file).pack(side="left")
    ttk.Label(top, textvariable=video_var, width=52, anchor="w").pack(side="left", padx=8)

    opt = ttk.Frame(root, padding=(8, 0))
    opt.pack(fill="x")

    mode_var = tk.StringVar(value="game")
    ttk.Radiobutton(opt, text="게임별로 자르기", variable=mode_var, value="game").pack(side="left")
    ttk.Radiobutton(opt, text="라운드별로 자르기", variable=mode_var, value="round").pack(side="left", padx=(8, 16))

    ttk.Label(opt, text="게임 구분 간격:").pack(side="left")
    gap_var = tk.IntVar(value=int(cut_games.DEFAULT_GAP))
    ttk.Spinbox(opt, from_=5, to=180, textvariable=gap_var, width=4).pack(side="left", padx=2)
    ttk.Label(opt, text="초").pack(side="left", padx=(0, 16))

    analyze_btn = ttk.Button(opt, text="분석")
    analyze_btn.pack(side="left", padx=4)
    cut_btn = ttk.Button(opt, text="클립 자르기", state="disabled")
    cut_btn.pack(side="left", padx=4)
    open_btn = ttk.Button(opt, text="클립 폴더 열기", state="disabled")
    open_btn.pack(side="left", padx=4)

    # ----- 결과 표
    cols = ("번호", "시작", "끝", "길이", "라운드", "캐릭터", "비고")
    tree = ttk.Treeview(root, columns=cols, show="headings")
    scroll = ttk.Scrollbar(root, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=scroll.set)
    for c, w in zip(cols, (45, 85, 85, 70, 55, 160, 240)):
        tree.heading(c, text=c)
        tree.column(c, width=w, anchor="w")
    tree.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=6)
    scroll.pack(side="left", fill="y", pady=6)

    status_var = tk.StringVar(value="영상을 선택하세요")
    ttk.Label(root, textvariable=status_var, padding=6, relief="sunken").pack(fill="x", side="bottom")

    state = {"intervals": [], "duration": 0.0, "label": "game"}
    msg_q = queue.Queue()

    def poll():
        try:
            while True:
                kind, payload = msg_q.get_nowait()
                if kind == "status":
                    status_var.set(payload)
                elif kind == "error":
                    status_var.set("오류")
                    messagebox.showerror("실패", payload)
                    analyze_btn.config(state="normal")
                    cut_btn.config(state="normal" if state["intervals"] else "disabled")
                elif kind == "analyzed":
                    fill_tree(payload)
                    analyze_btn.config(state="normal")
                elif kind == "cut_done":
                    status_var.set(f"클립 {payload}개 저장 완료 → {detect.CLIP_DIR}")
                    analyze_btn.config(state="normal")
                    cut_btn.config(state="normal")
                    open_btn.config(state="normal")
        except queue.Empty:
            pass
        root.after(100, poll)

    def fill_tree(result):
        tree.delete(*tree.get_children())
        mode, rounds, games, duration, game_starts, names = result
        state["duration"] = duration
        state["suffixes"] = None
        if mode == "game":
            state["label"] = "game"
            intervals, suffixes = [], []
            for i, g in enumerate(games, 1):
                s = game_starts[i - 1] if game_starts and game_starts[i - 1] is not None else g[0][0]
                e = g[-1][1]
                intervals.append((s, e))
                cl, cr, my_side = names[i - 1] if names else (None, None, None)
                if my_side == "left":
                    chars = f"{cl or '?'}(나) vs {cr or '?'}"
                    suffixes.append(f"{cl}_vs_{cr}" if cl and cr else None)
                elif my_side == "right":
                    chars = f"{cr or '?'}(나) vs {cl or '?'}"
                    suffixes.append(f"{cr}_vs_{cl}" if cl and cr else None)
                else:
                    chars = f"{cl or '?'} vs {cr or '?'}" if (cl or cr) else ""
                    suffixes.append(f"{cl}_vs_{cr}" if cl and cr else None)
                note = "⚠ 게임 여러 판이 붙었을 수 있음 (간격을 낮춰보세요)" if len(g) >= 6 else ""
                tree.insert("", "end", values=(i, fmt_ts(s), fmt_ts(e), f"{e - s:.0f}초", len(g), chars, note))
            state["intervals"], state["suffixes"] = intervals, suffixes
            status_var.set(f"게임 {len(games)}개 감지 (라운드 {len(rounds)}개) — 목록 확인 후 [클립 자르기]")
        else:
            state["label"] = "round"
            state["intervals"] = rounds
            for i, (s, e) in enumerate(rounds, 1):
                tree.insert("", "end", values=(i, fmt_ts(s), fmt_ts(e), f"{e - s:.0f}초", 1, "", ""))
            status_var.set(f"라운드 {len(rounds)}개 감지 — 목록 확인 후 [클립 자르기]")
        cut_btn.config(state="normal" if state["intervals"] else "disabled")

    def do_analyze():
        video = video_var.get()
        if not video or not os.path.exists(video):
            messagebox.showinfo("입력 필요", "먼저 영상 파일을 선택해주세요.")
            return
        analyze_btn.config(state="disabled")
        cut_btn.config(state="disabled")
        mode, gap = mode_var.get(), float(gap_var.get())

        def progress(sec, duration, n):
            pct = sec / duration * 100 if duration else 0
            msg_q.put(("status", f"분석 중... {fmt_ts(sec)} / {fmt_ts(duration)} ({pct:.0f}%) — 감지 {n}개"))

        def worker():
            try:
                rounds, duration = cut_games.detect_rounds(video, 0.7, progress=progress)
                games, game_starts, names = [], [], []
                if rounds and mode == "game":
                    games, _flags, game_starts, _signals = cut_games.group_games_smart(
                        video, rounds, gap, progress=lambda m: msg_q.put(("status", m)))
                    names = cut_games.extract_game_names(
                        video, games, progress=lambda m: msg_q.put(("status", m)))
                msg_q.put(("analyzed", (mode, rounds, games, duration, game_starts, names)))
                if not rounds:
                    msg_q.put(("status", "라운드를 찾지 못했습니다 — HUD 좌표(hud_config.json) 보정이 필요할 수 있어요"))
            except Exception as e:
                msg_q.put(("error", str(e)))

        threading.Thread(target=worker, daemon=True).start()

    def do_cut():
        video = video_var.get()
        if not state["intervals"]:
            return
        analyze_btn.config(state="disabled")
        cut_btn.config(state="disabled")
        status_var.set("클립 잘라내는 중... (재인코딩 없이 빠르게 처리됩니다)")

        def worker():
            try:
                outs = detect.cut_clips(video, state["intervals"], state["duration"],
                                        label=state["label"], suffixes=state.get("suffixes"))
                msg_q.put(("cut_done", len(outs)))
            except Exception as e:
                msg_q.put(("error", str(e)))

        threading.Thread(target=worker, daemon=True).start()

    def open_folder():
        if os.path.isdir(detect.CLIP_DIR):
            os.startfile(detect.CLIP_DIR)

    analyze_btn.config(command=do_analyze)
    cut_btn.config(command=do_cut)
    open_btn.config(command=open_folder)

    poll()
    root.mainloop()


if __name__ == "__main__":
    main()
