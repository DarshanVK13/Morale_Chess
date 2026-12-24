#!/usr/bin/env python3
"""
Morale Chess (GUI)  -  chess vs the computer, where every piece has a morale meter
=================================================================================
Requirements:   pip install pygame python-chess
Run:            python morale_chess_gui.py

Mouse:  click a piece, then click a highlighted square.
Keys:   U undo   F flip board   M menu   N new game   ESC menu / quit

MORALE (0-100, starts at 50; shown as the bar under each piece)
    Capture: attacker +15, friends near the capture +4.  Losing a piece: friends within
    2 squares -6, whole army -3/-3/-5/-10 for a knight/bishop/rook/queen.
"""

import random
import sys
import threading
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

START_MORALE = 50
INSPIRED_AT = 80
SHAKEN_BELOW = 30
BROKEN_BELOW = 10

CAPTURE_SHOCK = {chess.PAWN: 0, chess.KNIGHT: 3, chess.BISHOP: 3,
                 chess.ROOK: 5, chess.QUEEN: 10, chess.KING: 0}
PIECE_NAMES = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop",
               chess.ROOK: "rook", chess.QUEEN: "queen", chess.KING: "king"}
COLOR_NAMES = {chess.WHITE: "White", chess.BLACK: "Black"}


def tier_of(morale):
    if morale >= INSPIRED_AT:
        return "Inspired"
    if morale >= SHAKEN_BELOW:
        return "Steady"
    if morale >= BROKEN_BELOW:
        return "Shaken"
    return "Broken"


class MoraleGame:
    """A chess.Board plus a morale value for every piece."""

    def __init__(self, fen=None):
        self.board = chess.Board(fen) if fen else chess.Board()
        self.morale = {sq: START_MORALE for sq in chess.scan_forward(self.board.occupied)}
        self.stack = []
        self.events = []
        self.changes = []
        self.last = {}

    def copy(self):
        g = MoraleGame.__new__(MoraleGame)
        g.board = self.board.copy()
        g.morale = dict(self.morale)
        g.stack = list(self.stack)
        g.events, g.changes, g.last = [], [], {}
        return g

    # ---- moves ------------------------------------------------------------
    def allowed_moves(self):
        return list(self.board.legal_moves)

    # ---- making and unmaking moves ----------------------------------------
    def push(self, move, log=False):
        b = self.board
        us, them = b.turn, not b.turn
        frm, to = move.from_square, move.to_square
        ptype = b.piece_type_at(frm)
        is_capture = b.is_capture(move)
        cap_sq = captured_type = None
        if is_capture:
            cap_sq = (to - 8 if us == chess.WHITE else to + 8) if b.is_en_passant(move) else to
            captured_type = b.piece_type_at(cap_sq)
        castling = b.is_castling(move)
        rook_from = rook_to = None
        if castling:
            rank = chess.square_rank(frm)
            kingside = chess.square_file(to) > chess.square_file(frm)
            rook_from = chess.square(7 if kingside else 0, rank)
            rook_to = chess.square(5 if kingside else 3, rank)

        b.push(move)

        self.stack.append(self.morale)
        m = dict(self.morale)
        self.morale = m
        if cap_sq is not None:
            m.pop(cap_sq, None)
        m[to] = m.pop(frm)
        if castling:
            m[rook_to] = m.pop(rook_from)
        base = dict(m) if log else None
        ev = [] if log else None

        def bump(sq, delta):
            m[sq] = max(0, min(100, m[sq] + delta))

        def squares(color):
            return list(chess.scan_forward(b.occupied_co[color]))

        who = f"{COLOR_NAMES[us]} {PIECE_NAMES[ptype]}"

        if is_capture:
            bump(to, 15)
            if log:
                ev.append(f"{who} is emboldened by the kill (+15).")
            victims = squares(them)
            near = 0
            for sq in victims:
                if chess.square_distance(sq, cap_sq) <= 2:
                    bump(sq, -6)
                    near += 1
            shock = CAPTURE_SHOCK[captured_type]
            if shock:
                for sq in victims:
                    bump(sq, -shock)
            for sq in squares(us):
                if sq != to and chess.square_distance(sq, to) <= 2:
                    bump(sq, 4)
            if log:
                if near:
                    ev.append(f"{near} nearby {COLOR_NAMES[them]} piece(s) are rattled (-6).")
                if shock:
                    ev.append(f"The {COLOR_NAMES[them]} army reels from losing a "
                              f"{PIECE_NAMES[captured_type]} (-{shock}).")

        if log:
            changes = []
            for sq, old in base.items():
                pt = b.piece_type_at(sq)
                if pt is None or pt == chess.KING or sq not in m:
                    continue
                if tier_of(old) != tier_of(m[sq]):
                    changes.append((sq, tier_of(old), tier_of(m[sq])))
                    ev.append(f"{COLOR_NAMES[b.color_at(sq)]} {PIECE_NAMES[pt]} on "
                              f"{chess.square_name(sq)}: {tier_of(old)} -> {tier_of(m[sq])}")
            self.events = ev
            self.changes = changes
            self.last = {"cap_sq": cap_sq, "to": to}

    def pop(self):
        self.board.pop()
        self.morale = self.stack.pop()


def describe(board, move):
    return board.san(move)


PIECE_VALUES = {chess.PAWN: 100, chess.KNIGHT: 320, chess.BISHOP: 330,
                chess.ROOK: 500, chess.QUEEN: 900, chess.KING: 0}
TIER_MULT = {"Inspired": 1.10, "Steady": 1.0, "Shaken": 0.90, "Broken": 0.70}

PAWN_TABLE = [0, 0, 0, 0, 0, 0, 0, 0, 50, 50, 50, 50, 50, 50, 50, 50, 10, 10, 20, 30, 30, 20, 10, 10,
              5, 5, 10, 25, 25, 10, 5, 5, 0, 0, 0, 20, 20, 0, 0, 0, 5, -5, -10, 0, 0, -10, -5, 5,
              5, 10, 10, -20, -20, 10, 10, 5, 0, 0, 0, 0, 0, 0, 0, 0]
KNIGHT_TABLE = [-50, -40, -30, -30, -30, -30, -40, -50, -40, -20, 0, 0, 0, 0, -20, -40,
                -30, 0, 10, 15, 15, 10, 0, -30, -30, 5, 15, 20, 20, 15, 5, -30,
                -30, 0, 15, 20, 20, 15, 0, -30, -30, 5, 10, 15, 15, 10, 5, -30,
                -40, -20, 0, 5, 5, 0, -20, -40, -50, -40, -30, -30, -30, -30, -40, -50]
BISHOP_TABLE = [-20, -10, -10, -10, -10, -10, -10, -20, -10, 0, 0, 0, 0, 0, 0, -10,
                -10, 0, 5, 10, 10, 5, 0, -10, -10, 5, 5, 10, 10, 5, 5, -10,
                -10, 0, 10, 10, 10, 10, 0, -10, -10, 10, 10, 10, 10, 10, 10, -10,
                -10, 5, 0, 0, 0, 0, 5, -10, -20, -10, -10, -10, -10, -10, -10, -20]
ROOK_TABLE = [0, 0, 0, 0, 0, 0, 0, 0, 5, 10, 10, 10, 10, 10, 10, 5, -5, 0, 0, 0, 0, 0, 0, -5,
              -5, 0, 0, 0, 0, 0, 0, -5, -5, 0, 0, 0, 0, 0, 0, -5, -5, 0, 0, 0, 0, 0, 0, -5,
              -5, 0, 0, 0, 0, 0, 0, -5, 0, 0, 0, 5, 5, 0, 0, 0]
QUEEN_TABLE = [-20, -10, -10, -5, -5, -10, -10, -20, -10, 0, 0, 0, 0, 0, 0, -10,
               -10, 0, 5, 5, 5, 5, 0, -10, -5, 0, 5, 5, 5, 5, 0, -5,
               0, 0, 5, 5, 5, 5, 0, -5, -10, 5, 5, 5, 5, 5, 0, -10,
               -10, 0, 5, 0, 0, 0, 0, -10, -20, -10, -10, -5, -5, -10, -10, -20]
KING_TABLE = [-30, -40, -40, -50, -50, -40, -40, -30, -30, -40, -40, -50, -50, -40, -40, -30,
              -30, -40, -40, -50, -50, -40, -40, -30, -30, -40, -40, -50, -50, -40, -40, -30,
              -20, -30, -30, -40, -40, -30, -30, -20, -10, -20, -20, -20, -20, -20, -20, -10,
              20, 20, 0, 0, 0, 0, 20, 20, 20, 30, 10, 0, 0, 10, 30, 20]
PIECE_TABLES = {chess.PAWN: PAWN_TABLE, chess.KNIGHT: KNIGHT_TABLE, chess.BISHOP: BISHOP_TABLE,
                chess.ROOK: ROOK_TABLE, chess.QUEEN: QUEEN_TABLE, chess.KING: KING_TABLE}


def evaluate(game):
    b = game.board
    if b.is_checkmate():
        return -99999 if b.turn == chess.WHITE else 99999
    if b.is_stalemate() or b.is_insufficient_material() or b.can_claim_draw():
        return 0
    score = 0.0
    for sq in chess.scan_forward(b.occupied):
        piece = b.piece_at(sq)
        white = piece.color == chess.WHITE
        idx = sq if white else chess.square_mirror(sq)
        total = PIECE_TABLES[piece.piece_type][idx]
        if piece.piece_type != chess.KING:
            mo = game.morale[sq]
            total += PIECE_VALUES[piece.piece_type] * TIER_MULT[tier_of(mo)] + (mo - 50) * 0.4
        score += total if white else -total
    mobility = 2 * b.legal_moves.count()
    return score + (mobility if b.turn == chess.WHITE else -mobility)


def order_moves(board, moves):
    def score(move):
        s = 0
        if board.is_capture(move):
            s += 10
        if move.promotion:
            s += 9
        if board.gives_check(move):
            s += 5
        return -s
    return sorted(moves, key=score)


def minimax(game, depth, alpha, beta, maximizing):
    if depth == 0 or game.board.is_game_over():
        return evaluate(game)
    best = -float("inf") if maximizing else float("inf")
    for move in order_moves(game.board, game.allowed_moves()):
        game.push(move)
        val = minimax(game, depth - 1, alpha, beta, not maximizing)
        game.pop()
        if maximizing:
            best = max(best, val)
            alpha = max(alpha, best)
        else:
            best = min(best, val)
            beta = min(beta, best)
        if beta <= alpha:
            break
    return best


def choose_computer_move(game, depth, randomness=0.0):
    moves = game.allowed_moves()
    if not moves:
        return None
    maximizing = game.board.turn == chess.WHITE
    best_move, best_val = None, (-float("inf") if maximizing else float("inf"))
    scored = []
    for move in order_moves(game.board, moves):
        game.push(move)
        val = minimax(game, depth - 1, -float("inf"), float("inf"), not maximizing)
        game.pop()
        scored.append((move, val))
        if (maximizing and val > best_val) or (not maximizing and val < best_val):
            best_val, best_move = val, move
    if randomness > 0 and random.random() < randomness:
        scored.sort(key=lambda x: x[1], reverse=maximizing)
        return random.choice(scored[:max(1, len(scored) * 2 // 5)])[0]
    return best_move


DIFFICULTIES = {
    "1": {"name": "Easy", "depth": 1, "randomness": 0.6},
    "2": {"name": "Medium", "depth": 2, "randomness": 0.15},
    "3": {"name": "Hard", "depth": 3, "randomness": 0.0},
    "4": {"name": "Expert (slow)", "depth": 4, "randomness": 0.0},
}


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
TIER_COLOR = {"Inspired": GOLD, "Steady": (112, 188, 112),
              "Shaken": (240, 150, 40), "Broken": (216, 62, 62)}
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
        pygame.display.set_caption("Morale Chess")
        self.screen = pygame.display.set_mode((W, H))
        self.clock = pygame.time.Clock()
        pick = "segoeui,helveticaneue,arial,dejavusans,sans"
        self.f_title = pygame.font.SysFont(pick, 34, bold=True)
        self.f_h = pygame.font.SysFont(pick, 20, bold=True)
        self.f_body = pygame.font.SysFont(pick, 16)
        self.f_small = pygame.font.SysFont(pick, 14)
        self._build_glyphs()
        self.state = "menu"
        self.diff_key, self.human = "2", chess.WHITE
        self.game = None
        self.flip = False
        self.hover = None
        self.ai_gen = 0
        self.ai_result = None
        self.thinking = False
        self.flash_msg = ("", 0, TEXT)
        # per-game state (also needed while the menu is showing)
        self.sel, self.targets = None, {}
        self.log, self.anim, self.effects, self.promo = [], None, [], None
        self._make_buttons()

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
        self.menu_diff = [Button((60, 150 + i * 54, 380, 44), d["name"], k)
                          for i, (k, d) in enumerate(DIFFICULTIES.items())]
        self.menu_side = [Button((60, 420, 184, 44), "White", chess.WHITE),
                          Button((256, 420, 184, 44), "Black", chess.BLACK)]
        self.menu_start = Button((60, 500, 380, 56), "Start game")
        self.btn_undo = Button((662, 604, 100, 36), "Undo (U)")
        self.btn_flip = Button((772, 604, 100, 36), "Flip (F)")
        self.btn_menu = Button((882, 604, 100, 36), "Menu (M)")

    # ---- game flow -----------------------------------------------------------
    def start_game(self):
        self.game = MoraleGame()
        self.flip = self.human == chess.BLACK
        self.sel, self.targets = None, {}
        self.log, self.anim, self.effects, self.promo = [], None, [], None
        self.ai_gen += 1
        self.ai_result, self.thinking = None, False
        self.state = "play"
        d = DIFFICULTIES[self.diff_key]["name"]
        self.add_log(f"New game vs computer ({d}). You are {COLOR_NAMES[self.human]}.", MUTED)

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

    def play_move(self, move, who="You"):
        g, b = self.game, self.game.board
        text = describe(b, move)
        piece = b.piece_at(move.from_square)
        g.push(move, log=True)
        self.after_move(who, text, move, piece)
        self.deselect()

    def after_move(self, who, text, move, piece):
        g = self.game
        now = time.time()
        self.anim = {"from": move.from_square, "to": move.to_square, "piece": piece, "t0": now, "dur": 0.22}
        col = (200, 220, 255) if who == "You" else (255, 205, 160)
        self.add_log(f"{who}: {text}", col)
        if g.last.get("cap_sq") is not None:
            self.effects.append({"sq": g.last["cap_sq"], "color": (230, 70, 70), "t0": now, "big": True})
        if g.board.is_check() and not g.board.is_checkmate():
            self.flash("Check!", (255, 120, 100), 1.8)

    def undo(self):
        if self.thinking or not self.game.board.move_stack:
            return
        self.game.pop()
        while self.game.board.move_stack and self.game.board.turn != self.human:
            self.game.pop()
        self.deselect()
        self.promo, self.anim = None, None
        self.add_log("Move taken back.", MUTED)

    # ---- AI thread -------------------------------------------------------------
    def update(self):
        now = time.time()
        self.effects = [e for e in self.effects if now - e["t0"] < 0.9]
        if self.anim and now - self.anim["t0"] > self.anim["dur"]:
            self.anim = None
        if self.state != "play" or self.over:
            return
        if self.game.board.turn != self.human:
            if not self.thinking and self.ai_result is None:
                self.start_ai()
            elif self.ai_result is not None and self.anim is None:
                mv, self.ai_result, self.thinking = self.ai_result, None, False
                if mv != "none" and mv in self.game.allowed_moves():
                    self.play_move(mv, "Computer")

    def start_ai(self):
        self.thinking = True
        self.ai_result = None
        g = self.game.copy()
        gen = self.ai_gen
        d = DIFFICULTIES[self.diff_key]

        def work():
            mv = choose_computer_move(g, d["depth"], d["randomness"])
            if gen == self.ai_gen:
                self.ai_result = mv if mv is not None else "none"
        threading.Thread(target=work, daemon=True).start()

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
        if self.state == "menu":
            for b in self.menu_diff:
                if b.hit(pos):
                    self.diff_key = b.key
            for b in self.menu_side:
                if b.hit(pos):
                    self.human = b.key
            if self.menu_start.hit(pos):
                self.start_game()
            return
        if self.btn_undo.hit(pos):
            return self.undo()
        if self.btn_flip.hit(pos):
            self.flip = not self.flip
            return
        if self.btn_menu.hit(pos):
            self.ai_gen += 1
            self.state = "menu"
            return
        if self.promo:
            self.click_promo(pos)
            return
        sq = self.sq_at(pos)
        if sq is not None:
            self.click_square(sq)

    def click_square(self, sq):
        b = self.game.board
        if self.thinking or self.over or b.turn != self.human or self.anim:
            return
        if self.sel is not None and sq in self.targets:
            mvs = self.targets[sq]
            if len(mvs) > 1:
                self.promo = mvs
            else:
                self.play_move(mvs[0])
            return
        piece = b.piece_at(sq)
        if piece and piece.color == self.human:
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
        if self.state == "menu":
            if key in (pygame.K_1, pygame.K_2, pygame.K_3, pygame.K_4):
                self.diff_key = str(key - pygame.K_0)
            elif key == pygame.K_w:
                self.human = chess.WHITE
            elif key == pygame.K_b:
                self.human = chess.BLACK
            elif key in (pygame.K_RETURN, pygame.K_SPACE):
                self.start_game()
            elif key == pygame.K_ESCAPE:
                pygame.quit()
                sys.exit()
            return
        if key == pygame.K_u:
            self.undo()
        elif key == pygame.K_f:
            self.flip = not self.flip
        elif key == pygame.K_n:
            self.start_game()
        elif key in (pygame.K_m, pygame.K_ESCAPE):
            self.ai_gen += 1
            self.state = "menu"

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
        if self.state == "menu":
            self.draw_menu(mouse)
        else:
            self.draw_board()
            self.draw_panel(mouse)
            if self.promo:
                self.draw_promo()
            elif self.over:
                self.draw_over()
        pygame.display.flip()

    # ---- menu ----------------------------------------------------------------------
    def draw_menu(self, mouse):
        self.text("MORALE CHESS", self.f_title, GOLD, (60, 50))
        self.text("Every piece has a morale meter (the bar under it).", self.f_body, MUTED, (60, 96))
        self.text("Difficulty", self.f_h, TEXT, (60, 122))
        for b in self.menu_diff:
            b.selected = b.key == self.diff_key
            b.draw(self.screen, self.f_body, mouse)
        self.text("Play as", self.f_h, TEXT, (60, 392))
        for b in self.menu_side:
            b.selected = b.key == self.human
            b.draw(self.screen, self.f_body, mouse)
        self.menu_start.selected = True
        self.menu_start.draw(self.screen, self.f_h, mouse)
        if not self.symbol_ok:
            self.text("(no chess-symbol font found: showing letters)", self.f_small, MUTED, (60, 570))

        x, y = 520, 50
        pygame.draw.rect(self.screen, PANEL, (500, 36, 480, 590), border_radius=12)
        self.text("How to play", self.f_h, TEXT, (x, y))
        y += 38
        for line in ("Click a piece, then click a highlighted square.",
                     "Dots are quiet moves; red rings are captures.",
                     "Pawns promote with a pop-up picker.",
                     "The bar under each piece is its morale.",
                     "U undo    F flip board    M menu    N new game"):
            self.text(line, self.f_body, TEXT, (x, y))
            y += 34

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
        s, g = self.screen, self.game
        piece = g.board.piece_at(sq)
        if piece is None:
            return
        mo = g.morale[sq]
        glyph = self.glyphs[(piece.color, piece.piece_type)]
        s.blit(glyph, glyph.get_rect(center=(x + SQ / 2, y + SQ / 2 - 3)))
        # morale bar
        bx, by, bw = x + 10, y + SQ - 9, SQ - 20
        pygame.draw.rect(s, (30, 28, 26), (bx, by, bw, 5), border_radius=2)
        pygame.draw.rect(s, TIER_COLOR[tier_of(mo)], (bx, by, max(2, int(bw * mo / 100)), 5), border_radius=2)

    def draw_promo(self):
        ov = pygame.Surface((8 * SQ, 8 * SQ), pygame.SRCALPHA)
        ov.fill((0, 0, 0, 150))
        self.screen.blit(ov, (BX, BY))
        self.text("Promote to:", self.f_h, TEXT, (BX + 4 * SQ, BY + 4 * SQ - 70), "midbottom")
        mouse = pygame.mouse.get_pos()
        for rect, mv in self.promo_rects():
            pygame.draw.rect(self.screen, (92, 88, 82) if rect.collidepoint(mouse) else PANEL2, rect, border_radius=10)
            gl = self.glyph_big[(self.human, mv.promotion)]
            self.screen.blit(gl, gl.get_rect(center=rect.center))

    def draw_over(self):
        ov = pygame.Surface((8 * SQ, 120), pygame.SRCALPHA)
        ov.fill((0, 0, 0, 175))
        self.screen.blit(ov, (BX, BY + 4 * SQ - 60))
        self.text(game_result(self.game.board), self.f_title, TEXT, (BX + 4 * SQ, BY + 4 * SQ - 18), "center")
        self.text("N: new game    U: undo    M: menu", self.f_body, MUTED, (BX + 4 * SQ, BY + 4 * SQ + 26), "center")

    # ---- side panel ----------------------------------------------------------------------
    def draw_panel(self, mouse):
        s, g = self.screen, self.game
        b = g.board
        x0, pw = 662, 322
        pygame.draw.rect(s, PANEL, (x0 - 14, 12, pw + 28, H - 24), border_radius=12)
        self.text("MORALE CHESS", self.f_h, GOLD, (x0, 22))
        d = DIFFICULTIES[self.diff_key]["name"]
        self.text(f"vs Computer ({d})", self.f_small, MUTED, (x0 + pw, 26), "topright")

        # status
        now = time.time()
        if now < self.flash_msg[1]:
            status, scol = self.flash_msg[0], self.flash_msg[2]
        elif self.over:
            status, scol = game_result(b), GOLD
        elif self.thinking or b.turn != self.human:
            status, scol = "Computer is thinking" + "." * (int(now * 3) % 4), MUTED
        else:
            status, scol = ("Your move - CHECK!" if b.is_check() else "Your move"), TEXT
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

        for btn in (self.btn_undo, self.btn_flip, self.btn_menu):
            btn.enabled = not (btn is self.btn_undo and (self.thinking or not b.move_stack))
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
                elif e.type == pygame.MOUSEMOTION and self.state == "play":
                    self.hover = self.sq_at(e.pos)
                elif e.type == pygame.KEYDOWN:
                    self.on_key(e.key)
            self.update()
            self.draw()
            self.clock.tick(60)


if __name__ == "__main__":
    App().run()
