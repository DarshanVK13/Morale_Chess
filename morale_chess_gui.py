#!/usr/bin/env python3
"""
Chess (GUI), two players on one screen
======================================
Requirements:   pip install pygame python-chess
Run:            python morale_chess_gui.py

Mouse:  click a piece, then click a highlighted square.
Keys:   U undo   F flip board   N new game   ESC quit
"""

import sys
import time

try:
    import chess
except ImportError:
    print("This program needs python-chess:  pip install python-chess")
    sys.exit(1)
try:
    import pygame
except ImportError:
    print("This program needs pygame:  pip install pygame")
    sys.exit(1)


# ==========================================================================
# ENGINE: morale model, power-ups, evaluation, search
# ==========================================================================

PIECE_NAMES = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop",
               chess.ROOK: "rook", chess.QUEEN: "queen", chess.KING: "king"}
COLOR_NAMES = {chess.WHITE: "White", chess.BLACK: "Black"}


class Game:
    """A chess.Board wrapper offering the push/pop/copy interface the AI and GUI use."""

    def __init__(self, fen=None):
        self.board = chess.Board(fen) if fen else chess.Board()
        self.changes = []
        self.last = {}

    def copy(self):
        g = Game.__new__(Game)
        g.board = self.board.copy()
        g.changes, g.last = [], {}
        return g

    def allowed_moves(self):
        return list(self.board.legal_moves)

    def push(self, move, log=False):
        b = self.board
        cap_sq = None
        if b.is_capture(move):
            if b.is_en_passant(move):
                cap_sq = move.to_square - 8 if b.turn == chess.WHITE else move.to_square + 8
            else:
                cap_sq = move.to_square
        b.push(move)
        self.last = {"cap_sq": cap_sq, "to": move.to_square}

    def pop(self):
        self.board.pop()


def describe(board, move):
    return board.san(move)


def game_result(board):
    if board.is_checkmate():
        return f"Checkmate! {'Black' if board.turn == chess.WHITE else 'White'} wins."
    if board.is_stalemate():
        return "Stalemate - draw."
    if board.is_insufficient_material():
        return "Draw by insufficient material."
    if board.can_claim_draw():
        return "Draw (repetition / 50-move rule)."
    return "Game over."


# ==========================================================================
# GUI
# ==========================================================================

W, H = 1010, 660
SQ = 76
BX, BY = 34, 22

BG, PANEL, PANEL2 = (36, 34, 31), (48, 45, 42), (60, 57, 53)
TEXT, MUTED = (236, 233, 227), (160, 155, 147)
GOLD = (245, 196, 60)
LIGHT_SQ, DARK_SQ = (240, 217, 181), (181, 136, 99)
GLYPH_CHARS = {chess.KING: "\u265A", chess.QUEEN: "\u265B", chess.ROOK: "\u265C",
               chess.BISHOP: "\u265D", chess.KNIGHT: "\u265E", chess.PAWN: "\u265F"}
SYMBOL_FONT_NAMES = ["segoeuisymbol", "applesymbols", "dejavusans", "dejavusansmono",
                     "freeserif", "notosanssymbols2", "symbola", "arialunicodems", "menlo"]


def wrap(font, text, width):
    lines, cur = [], ""
    for word in text.split():
        trial = (cur + " " + word).strip()
        if font.size(trial)[0] <= width:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


class Button:
    def __init__(self, rect, label, key=None):
        self.rect, self.label, self.key = pygame.Rect(rect), label, key
        self.enabled, self.selected = True, False

    def draw(self, surf, font, mouse):
        hover = self.enabled and self.rect.collidepoint(mouse)
        if self.selected:
            col, fg = (GOLD if self.enabled else MUTED), (30, 26, 12)
        else:
            col = (86, 82, 77) if hover else PANEL2
            fg = TEXT if self.enabled else (110, 106, 100)
        pygame.draw.rect(surf, col, self.rect, border_radius=8)
        img = font.render(self.label, True, fg)
        surf.blit(img, img.get_rect(center=self.rect.center))

    def hit(self, pos):
        return self.enabled and self.rect.collidepoint(pos)


class App:
    def __init__(self):
        pygame.init()
        pygame.display.set_caption("Chess")
        self.screen = pygame.display.set_mode((W, H))
        self.clock = pygame.time.Clock()
        pick = "segoeui,helveticaneue,arial,dejavusans,sans"
        self.f_title = pygame.font.SysFont(pick, 34, bold=True)
        self.f_h = pygame.font.SysFont(pick, 20, bold=True)
        self.f_body = pygame.font.SysFont(pick, 16)
        self.f_small = pygame.font.SysFont(pick, 14)
        self._build_glyphs()
        self.flip = False
        self.hover = None
        self.flash_msg = ("", 0, TEXT)
        self._make_buttons()
        self.start_game()

    # ---- assets ------------------------------------------------------------
    def _build_glyphs(self):
        self.glyphs, self.glyph_big = {}, {}
        font = None
        for name in SYMBOL_FONT_NAMES:
            path = pygame.font.match_font(name)
            if not path:
                continue
            try:
                f = pygame.font.Font(path, 62)
                if f.metrics("\u265E")[0] is not None:
                    font = f
                    break
            except Exception:
                continue
        self.symbol_ok = font is not None
        for color in (chess.WHITE, chess.BLACK):
            fill = (250, 249, 243) if color == chess.WHITE else (46, 46, 52)
            edge = (30, 28, 26) if color == chess.WHITE else (232, 230, 222)
            for pt, ch in GLYPH_CHARS.items():
                if font:
                    base, out = font.render(ch, True, fill), font.render(ch, True, edge)
                    w, h = base.get_size()
                    surf = pygame.Surface((w + 8, h + 8), pygame.SRCALPHA)
                    for dx, dy in [(-2, 0), (2, 0), (0, -2), (0, 2), (-2, -2), (2, 2), (-2, 2), (2, -2)]:
                        surf.blit(out, (4 + dx, 4 + dy))
                    surf.blit(base, (4, 4))
                else:                                  # fallback: lettered discs
                    surf = pygame.Surface((60, 60), pygame.SRCALPHA)
                    pygame.draw.circle(surf, edge, (30, 30), 28)
                    pygame.draw.circle(surf, fill, (30, 30), 25)
                    t = self.f_h.render(chess.piece_symbol(pt).upper(), True, edge)
                    surf.blit(t, t.get_rect(center=(30, 30)))
                self.glyphs[(color, pt)] = surf
                self.glyph_big[(color, pt)] = pygame.transform.smoothscale(
                    surf, (int(surf.get_width() * 0.9), int(surf.get_height() * 0.9)))

    def _make_buttons(self):
        self.btn_undo = Button((662, 604, 100, 36), "Undo (U)")
        self.btn_flip = Button((772, 604, 100, 36), "Flip (F)")
        self.btn_new = Button((882, 604, 100, 36), "New (N)")

    # ---- game flow -----------------------------------------------------------
    def start_game(self):
        self.game = Game()
        self.sel, self.targets = None, {}
        self.log, self.anim, self.effects, self.promo = [], None, [], None
        self.add_log("New game. White to move.", MUTED)

    @property
    def over(self):
        return self.game is not None and self.game.board.is_game_over()

    def add_log(self, text, color=TEXT):
        self.log.append((text, color))
        del self.log[:-60]

    def flash(self, text, color=(255, 140, 120), secs=2.5):
        self.flash_msg = (text, time.time() + secs, color)

    def select(self, sq):
        g = self.game
        allowed = g.allowed_moves()
        self.sel, self.targets = sq, {}
        for mv in allowed:
            if mv.from_square == sq:
                self.targets.setdefault(mv.to_square, []).append(mv)
        if not self.targets:
            self.flash("That piece has no moves.", MUTED)

    def deselect(self):
        self.sel, self.targets = None, {}

    def play_move(self, move):
        g, b = self.game, self.game.board
        text = describe(b, move)
        who = COLOR_NAMES[b.turn]
        piece = b.piece_at(move.from_square)
        g.push(move, log=True)
        self.after_move(who, text, move, piece)
        self.deselect()

    def after_move(self, who, text, move, piece):
        g = self.game
        now = time.time()
        self.anim = {"from": move.from_square, "to": move.to_square, "piece": piece, "t0": now, "dur": 0.22}
        col = (200, 220, 255) if who == "White" else (255, 205, 160)
        self.add_log(f"{who}: {text}", col)
        if g.last.get("cap_sq") is not None:
            self.effects.append({"sq": g.last["cap_sq"], "color": (230, 70, 70), "t0": now, "big": True})
        if g.board.is_check() and not g.board.is_checkmate():
            self.flash("Check!", (255, 120, 100), 1.8)

    def undo(self):
        if not self.game.board.move_stack:
            return
        self.game.pop()
        self.deselect()
        self.promo, self.anim = None, None
        self.add_log("Move taken back.", MUTED)

    # ---- per-frame update ----------------------------------------
    def update(self):
        now = time.time()
        self.effects = [e for e in self.effects if now - e["t0"] < 0.9]
        if self.anim and now - self.anim["t0"] > self.anim["dur"]:
            self.anim = None

    # ---- coordinates -----------------------------------------------------------
    def sq_at(self, pos):
        x, y = pos[0] - BX, pos[1] - BY
        if not (0 <= x < 8 * SQ and 0 <= y < 8 * SQ):
            return None
        col, row = x // SQ, y // SQ
        return chess.square(7 - col, row) if self.flip else chess.square(col, 7 - row)

    def sq_xy(self, sq):
        f, r = chess.square_file(sq), chess.square_rank(sq)
        col, row = (7 - f, r) if self.flip else (f, 7 - r)
        return BX + col * SQ, BY + row * SQ

    # ---- input -------------------------------------------------------------------
    def on_click(self, pos):
        if self.btn_undo.hit(pos):
            return self.undo()
        if self.btn_flip.hit(pos):
            self.flip = not self.flip
            return
        if self.btn_new.hit(pos):
            self.start_game()
            return
        if self.promo:
            self.click_promo(pos)
            return
        sq = self.sq_at(pos)
        if sq is not None:
            self.click_square(sq)

    def click_square(self, sq):
        b = self.game.board
        if self.over or self.anim:
            return
        if self.sel is not None and sq in self.targets:
            mvs = self.targets[sq]
            if len(mvs) > 1:
                self.promo = mvs
            else:
                self.play_move(mvs[0])
            return
        piece = b.piece_at(sq)
        if piece and piece.color == b.turn:
            self.select(sq)
        else:
            self.deselect()

    def promo_rects(self):
        x0 = BX + 4 * SQ - 2 * 90
        return [(pygame.Rect(x0 + i * 90, BY + 4 * SQ - 45, 84, 90), mv)
                for i, mv in enumerate(sorted(self.promo, key=lambda m: -m.promotion))]

    def click_promo(self, pos):
        for rect, mv in self.promo_rects():
            if rect.collidepoint(pos):
                self.promo = None
                self.play_move(mv)
                return
        self.promo = None

    def on_key(self, key):
        if key == pygame.K_u:
            self.undo()
        elif key == pygame.K_f:
            self.flip = not self.flip
        elif key == pygame.K_n:
            self.start_game()
        elif key == pygame.K_ESCAPE:
            pygame.quit()
            sys.exit()

    # ---- drawing helpers ---------------------------------------------------------
    def text(self, s, font, color, pos, anchor="topleft"):
        img = font.render(s, True, color)
        rect = img.get_rect()
        setattr(rect, anchor, pos)
        self.screen.blit(img, rect)
        return rect

    def draw(self):
        mouse = pygame.mouse.get_pos()
        self.screen.fill(BG)
        self.draw_board()
        self.draw_panel(mouse)
        if self.promo:
            self.draw_promo()
        elif self.over:
            self.draw_over()
        pygame.display.flip()

    # ---- board -------------------------------------------------------------------------
    def draw_board(self):
        s, g = self.screen, self.game
        b = g.board
        t = time.time()
        for sq in chess.SQUARES:
            x, y = self.sq_xy(sq)
            light = (chess.square_file(sq) + chess.square_rank(sq)) % 2 == 1
            pygame.draw.rect(s, LIGHT_SQ if light else DARK_SQ, (x, y, SQ, SQ))
        # coordinates
        for i in range(8):
            f = 7 - i if self.flip else i
            r = i if self.flip else 7 - i
            self.text("abcdefgh"[f], self.f_small, MUTED, (BX + i * SQ + SQ // 2, BY + 8 * SQ + 4), "midtop")
            self.text(str(r + 1), self.f_small, MUTED, (BX - 8, BY + i * SQ + SQ // 2), "midright")
        # highlights
        def tint(sq, color, alpha):
            x, y = self.sq_xy(sq)
            ov = pygame.Surface((SQ, SQ), pygame.SRCALPHA)
            ov.fill((*color, alpha))
            s.blit(ov, (x, y))
        if b.move_stack:
            lm = b.move_stack[-1]
            tint(lm.from_square, (250, 230, 90), 85)
            tint(lm.to_square, (250, 230, 90), 110)
        if self.sel is not None:
            tint(self.sel, (90, 200, 120), 140)
        if b.is_check():
            ks = b.king(b.turn)
            if ks is not None:
                tint(ks, (230, 50, 50), 150)
        # pieces
        anim_to = self.anim["to"] if self.anim else None
        for sq in chess.scan_forward(b.occupied):
            if sq == anim_to:
                continue
            x, y = self.sq_xy(sq)
            self.draw_piece(sq, x, y, t)
        if self.anim:
            a = self.anim
            k = min(1.0, (t - a["t0"]) / a["dur"])
            k = 1 - (1 - k) ** 3
            fx, fy = self.sq_xy(a["from"])
            tx, ty = self.sq_xy(a["to"])
            self.draw_piece(a["to"], fx + (tx - fx) * k, fy + (ty - fy) * k, t)
        # move markers
        for sq, mvs in self.targets.items():
            x, y = self.sq_xy(sq)
            c = (x + SQ // 2, y + SQ // 2)
            capture = b.piece_at(sq) is not None
            if capture:
                pygame.draw.circle(s, (215, 60, 60), c, 33, 5)
            else:
                dot = pygame.Surface((SQ, SQ), pygame.SRCALPHA)
                pygame.draw.circle(dot, (40, 40, 40, 110), (SQ // 2, SQ // 2), 11)
                s.blit(dot, (x, y))
        # effects
        for e in self.effects:
            k = (t - e["t0"]) / 0.9
            x, y = self.sq_xy(e["sq"])
            r = int((14 + (46 if e["big"] else 30) * k))
            ring = pygame.Surface((SQ + 40, SQ + 40), pygame.SRCALPHA)
            pygame.draw.circle(ring, (*e["color"], int(230 * (1 - k))), (SQ // 2 + 20, SQ // 2 + 20), r, 4)
            s.blit(ring, (x - 20, y - 20))

    def draw_piece(self, sq, x, y, t):
        piece = self.game.board.piece_at(sq)
        if piece is None:
            return
        glyph = self.glyphs[(piece.color, piece.piece_type)]
        self.screen.blit(glyph, glyph.get_rect(center=(x + SQ / 2, y + SQ / 2 - 3)))

    def draw_promo(self):
        ov = pygame.Surface((8 * SQ, 8 * SQ), pygame.SRCALPHA)
        ov.fill((0, 0, 0, 150))
        self.screen.blit(ov, (BX, BY))
        self.text("Promote to:", self.f_h, TEXT, (BX + 4 * SQ, BY + 4 * SQ - 70), "midbottom")
        mouse = pygame.mouse.get_pos()
        for rect, mv in self.promo_rects():
            pygame.draw.rect(self.screen, (92, 88, 82) if rect.collidepoint(mouse) else PANEL2, rect, border_radius=10)
            gl = self.glyph_big[(self.game.board.turn, mv.promotion)]
            self.screen.blit(gl, gl.get_rect(center=rect.center))

    def draw_over(self):
        ov = pygame.Surface((8 * SQ, 120), pygame.SRCALPHA)
        ov.fill((0, 0, 0, 175))
        self.screen.blit(ov, (BX, BY + 4 * SQ - 60))
        self.text(game_result(self.game.board), self.f_title, TEXT, (BX + 4 * SQ, BY + 4 * SQ - 18), "center")
        self.text("N: new game    U: undo", self.f_body, MUTED, (BX + 4 * SQ, BY + 4 * SQ + 26), "center")

    # ---- side panel ----------------------------------------------------------------------
    def draw_panel(self, mouse):
        s, g = self.screen, self.game
        b = g.board
        x0, pw = 662, 322
        pygame.draw.rect(s, PANEL, (x0 - 14, 12, pw + 28, H - 24), border_radius=12)
        self.text("CHESS", self.f_h, GOLD, (x0, 22))
        self.text("two players", self.f_small, MUTED, (x0 + pw, 26), "topright")

        # status
        now = time.time()
        if now < self.flash_msg[1]:
            status, scol = self.flash_msg[0], self.flash_msg[2]
        elif self.over:
            status, scol = game_result(b), GOLD
        else:
            who = COLOR_NAMES[b.turn]
            status, scol = (f"{who} to move - CHECK!" if b.is_check() else f"{who} to move"), TEXT
        pygame.draw.rect(s, PANEL2, (x0, 52, pw, 34), border_radius=8)
        self.text(status, self.f_body, scol, (x0 + 12, 69), "midleft")

        # move list
        self.text("Moves", self.f_h, TEXT, (x0, 104))
        lines = []
        for txt, col in self.log:
            for i, ln in enumerate(wrap(self.f_small, txt, pw - 8)):
                lines.append((ln if i == 0 else "   " + ln, col))
        yy = 136
        for ln, col in lines[-28:]:
            self.text(ln, self.f_small, col, (x0, yy))
            yy += 16

        for btn in (self.btn_undo, self.btn_flip, self.btn_new):
            btn.enabled = not (btn is self.btn_undo and not b.move_stack)
            btn.draw(s, self.f_small, mouse)

    # ---- main loop -------------------------------------------------------------------------
    def run(self):
        while True:
            for e in pygame.event.get():
                if e.type == pygame.QUIT:
                    pygame.quit()
                    sys.exit()
                elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
                    self.on_click(e.pos)
                elif e.type == pygame.MOUSEMOTION:
                    self.hover = self.sq_at(e.pos)
                elif e.type == pygame.KEYDOWN:
                    self.on_key(e.key)
            self.update()
            self.draw()
            self.clock.tick(60)


if __name__ == "__main__":
    App().run()
