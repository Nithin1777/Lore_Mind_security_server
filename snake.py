import curses
import random
import os

# Hardcoded at build time via sed — cannot be overridden with an env var at runtime.
# DEV = no security checks; STAGING = full checks, Python source; PRODUCTION = full checks + Cython .so
BUILD_MODE = "DEV"
_license_token = None  # Set during bootstrap; referenced by spot_check inside game loop

HIGH_SCORE_FILE = "/tmp/snake_highscore.txt"

# Character glyphs (ASCII — no display server required)
HEAD_CHAR  = "@"
BODY_CHAR  = "O"
FOOD_CHAR  = "*"
BORDER_H   = "-"
BORDER_V   = "|"
CORNER     = "+"

# Color pair IDs
CP_SNAKE   = 1
CP_HEAD    = 2
CP_FOOD    = 3
CP_SCORE   = 4
CP_BORDER  = 5
CP_WARN    = 6
CP_DIM     = 7


def _init_colors():
    curses.start_color()
    curses.use_default_colors()
    curses.init_pair(CP_SNAKE,  curses.COLOR_GREEN,  -1)
    curses.init_pair(CP_HEAD,   curses.COLOR_CYAN,   -1)
    curses.init_pair(CP_FOOD,   curses.COLOR_RED,    -1)
    curses.init_pair(CP_SCORE,  curses.COLOR_YELLOW, -1)
    curses.init_pair(CP_BORDER, curses.COLOR_WHITE,  -1)
    curses.init_pair(CP_WARN,   curses.COLOR_RED,    -1)
    curses.init_pair(CP_DIM,    curses.COLOR_WHITE,  -1)


class SnakeGame:
    FRAME_MS = 120  # milliseconds per frame (lower = faster)

    def __init__(self, stdscr):
        self.stdscr = stdscr
        curses.curs_set(0)
        _init_colors()
        self.stdscr.timeout(self.FRAME_MS)
        self.high_score = _load_high_score()
        self._new_game()
        self._loop()

    # ------------------------------------------------------------------
    # Game lifecycle
    # ------------------------------------------------------------------

    def _new_game(self):
        self.score     = 0
        self.paused    = False
        self.direction = curses.KEY_RIGHT
        self.queued    = curses.KEY_RIGHT

        h, w = self.stdscr.getmaxyx()
        # Playfield is inside the border: rows 1..h-3, cols 1..w-2
        # Row h-2 is the hint bar; row h-1 may be unusable on some terms
        self.rows = h - 3   # usable game rows
        self.cols = w - 2   # usable game cols

        mid_r = self.rows // 2
        mid_c = self.cols // 2
        # Snake starts as three cells moving right
        self.snake = [[mid_r, mid_c], [mid_r, mid_c - 1], [mid_r, mid_c - 2]]
        self._place_food()

    def _place_food(self):
        while True:
            r = random.randint(0, self.rows - 1)
            c = random.randint(0, self.cols - 1)
            if [r, c] not in self.snake:
                self.food = [r, c]
                break

    # ------------------------------------------------------------------
    # Main loop
    # ------------------------------------------------------------------

    def _loop(self):
        while True:
            # ~30 % spot check (no-op in DEV; active in STAGING / PRODUCTION)
            if BUILD_MODE != "DEV" and random.random() < 0.30:
                from security.heartbeat import spot_check
                spot_check(_license_token, BUILD_MODE)

            self._draw()
            key = self.stdscr.getch()

            # Q / ESC to quit during gameplay
            if key in (ord('q'), ord('Q'), 27):
                return

            self._handle_key(key)

            if self.paused:
                continue

            if not self._step():
                if not self._game_over_screen():
                    return  # player chose to quit
                self._new_game()

    def _step(self) -> bool:
        """Advance snake one step. Returns False on collision."""
        self.direction = self.queued
        r, c = self.snake[0]

        if   self.direction == curses.KEY_UP:    r -= 1
        elif self.direction == curses.KEY_DOWN:  r += 1
        elif self.direction == curses.KEY_LEFT:  c -= 1
        elif self.direction == curses.KEY_RIGHT: c += 1

        # Wall collision
        if not (0 <= r < self.rows and 0 <= c < self.cols):
            return False
        # Self collision
        if [r, c] in self.snake[1:]:
            return False

        self.snake.insert(0, [r, c])
        if [r, c] == self.food:
            self.score += 1
            self._place_food()
        else:
            self.snake.pop()
        return True

    # ------------------------------------------------------------------
    # Input
    # ------------------------------------------------------------------

    def _handle_key(self, key):
        opp = {curses.KEY_UP: curses.KEY_DOWN, curses.KEY_DOWN: curses.KEY_UP,
               curses.KEY_LEFT: curses.KEY_RIGHT, curses.KEY_RIGHT: curses.KEY_LEFT}
        remap = {
            ord('w'): curses.KEY_UP,   ord('W'): curses.KEY_UP,
            ord('s'): curses.KEY_DOWN, ord('S'): curses.KEY_DOWN,
            ord('a'): curses.KEY_LEFT, ord('A'): curses.KEY_LEFT,
            ord('d'): curses.KEY_RIGHT,ord('D'): curses.KEY_RIGHT,
        }
        key = remap.get(key, key)
        if key in opp and key != opp.get(self.direction):
            self.queued = key
        elif key == ord(' '):
            self._toggle_pause()

    def _toggle_pause(self):
        self.paused = not self.paused
        if self.paused:
            h, w = self.stdscr.getmaxyx()
            msg = "  PAUSED — Space to Resume  "
            r = h // 2
            c = max(0, (w - len(msg)) // 2)
            self.stdscr.addstr(r, c, msg, curses.color_pair(CP_SCORE) | curses.A_BOLD | curses.A_REVERSE)
            self.stdscr.refresh()

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------

    def _draw(self):
        self.stdscr.erase()
        h, w = self.stdscr.getmaxyx()

        # Border (drawn around the playfield rows 0..rows-1, offset by 1 for the top bar)
        top    = 1
        bottom = self.rows + 1  # one past last playfield row
        left   = 0
        right  = self.cols + 1

        border_attr = curses.color_pair(CP_BORDER)
        # Top/bottom edges
        for c in range(left + 1, right):
            self._safe_addch(top,    c, BORDER_H, border_attr)
            self._safe_addch(bottom, c, BORDER_H, border_attr)
        # Left/right edges
        for r in range(top + 1, bottom):
            self._safe_addch(r, left,  BORDER_V, border_attr)
            self._safe_addch(r, right, BORDER_V, border_attr)
        # Corners
        for r, c in [(top, left), (top, right), (bottom, left), (bottom, right)]:
            self._safe_addch(r, c, CORNER, border_attr)

        # Score bar (row 0)
        score_str = f" Score: {self.score}   Best: {self.high_score} "
        self._safe_addstr(0, 2, score_str, curses.color_pair(CP_SCORE) | curses.A_BOLD)

        # Hint bar (row bottom+1)
        hint = " WASD/Arrows: Move | Space: Pause | Q: Quit "
        self._safe_addstr(bottom + 1, 2, hint, curses.color_pair(CP_DIM))

        # Food  (playfield coords offset by top+1 rows, left+1 cols)
        fr, fc = self.food
        self._safe_addch(fr + top + 1, fc + left + 1, FOOD_CHAR,
                         curses.color_pair(CP_FOOD) | curses.A_BOLD)

        # Snake
        for i, (sr, sc) in enumerate(self.snake):
            ch   = HEAD_CHAR if i == 0 else BODY_CHAR
            attr = curses.color_pair(CP_HEAD if i == 0 else CP_SNAKE) | curses.A_BOLD
            self._safe_addch(sr + top + 1, sc + left + 1, ch, attr)

        self.stdscr.refresh()

    def _game_over_screen(self) -> bool:
        """Returns True if player wants to restart, False to quit."""
        if self.score > self.high_score:
            self.high_score = self.score
            _save_high_score(self.high_score)
            new_record = True
        else:
            new_record = False

        self.stdscr.timeout(-1)  # block until keypress
        h, w = self.stdscr.getmaxyx()

        lines = ["GAME OVER"]
        if new_record:
            lines.append("*** NEW HIGH SCORE! ***")
        lines += [f"Score: {self.score}", "", "R — Restart    Q — Quit"]

        while True:
            self.stdscr.erase()
            start_r = h // 2 - len(lines) // 2
            for i, line in enumerate(lines):
                r = start_r + i
                c = max(0, (w - len(line)) // 2)
                attr = curses.color_pair(CP_FOOD) | curses.A_BOLD if i == 0 else curses.color_pair(CP_SCORE)
                self._safe_addstr(r, c, line, attr)
            self.stdscr.refresh()

            key = self.stdscr.getch()
            if key in (ord('r'), ord('R')):
                self.stdscr.timeout(self.FRAME_MS)
                return True
            if key in (ord('q'), ord('Q'), 27):  # 27 = ESC
                return False

    # ------------------------------------------------------------------
    # Safe drawing helpers (prevent curses addch crash at terminal edge)
    # ------------------------------------------------------------------

    def _safe_addch(self, r, c, ch, attr=0):
        h, w = self.stdscr.getmaxyx()
        if 0 <= r < h and 0 <= c < w - 1:
            try:
                self.stdscr.addch(r, c, ch, attr)
            except curses.error:
                pass

    def _safe_addstr(self, r, c, s, attr=0):
        h, w = self.stdscr.getmaxyx()
        if 0 <= r < h and 0 <= c < w - 1:
            try:
                self.stdscr.addstr(r, c, s[:max(0, w - 1 - c)], attr)
            except curses.error:
                pass


# ------------------------------------------------------------------
# High-score persistence
# ------------------------------------------------------------------

def _load_high_score() -> int:
    try:
        with open(HIGH_SCORE_FILE) as f:
            return int(f.read().strip())
    except Exception:
        return 0


def _save_high_score(score: int):
    try:
        with open(HIGH_SCORE_FILE, "w") as f:
            f.write(str(score))
    except Exception:
        pass


# ------------------------------------------------------------------
# Entry point
# ------------------------------------------------------------------

def _main(stdscr):
    SnakeGame(stdscr)


def main():
    global _license_token
    if BUILD_MODE != "DEV":
        from security.antidebug     import is_debugger_attached, start_debug_watchdog
        from security.integrity     import verify_integrity
        from security.maintenance   import load_maintenance_token
        from security.heartbeat     import start_heartbeat
        from security.alerting      import emit_tamper_event
        from security.remote_check  import remote_validate, acquire_lease
        load_maintenance_token()

        try:
            _license_token = open("/run/secrets/license_token").read().strip()
        except FileNotFoundError:
            raise SystemExit("License token not found. Mount /run/secrets/license_token.")

        # 1 — Remote license validation (primary authority)
        valid, info = remote_validate(_license_token, BUILD_MODE)
        if not valid:
            emit_tamper_event("LICENSE_INVALID_REMOTE", "CRITICAL")
            raise SystemExit(f"Remote license verification failed: {info}")

        # 2 — Acquire a seat lease from the server
        lease = acquire_lease(_license_token)
        if not lease.get("leased"):
            reason = lease.get("error", "unknown")
            emit_tamper_event("LEASE_DENIED", "HIGH")
            raise SystemExit(f"License seat lease denied: {reason}")

        # 3 — Anti-debug (also starts randomised watchdog thread)
        if is_debugger_attached():
            emit_tamper_event("TRACER_PID_DETECTED", "HIGH")
            raise SystemExit("Debugger detected.")
        start_debug_watchdog()

        # 4 — Binary integrity self-check (hash baked at build time, not first-run)
        if not verify_integrity():
            emit_tamper_event("BINARY_INTEGRITY_FAIL", "CRITICAL")
            raise SystemExit("Integrity check failed.")

        # 5 — Heartbeat: re-runs all checks (local + remote) every 30-120s in background
        start_heartbeat(_license_token, BUILD_MODE)

        # 6 — PRODUCTION-only: container hardening enforcement
        if BUILD_MODE == "PRODUCTION":
            from security.hardening import enforce_hardening
            enforce_hardening()

    curses.wrapper(_main)


if __name__ == "__main__":
    main()
