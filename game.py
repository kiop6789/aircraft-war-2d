"""
╔══════════════════════════════════════════════════════════════════╗
║          A I R C R A F T   W A R  ✈  2 D  –  ÉDITION DELUXE     ║
║                                                                  ║
║  • Solo / Co-op local 2 joueurs / Multijoueur réseau             ║
║  • Pseudo-3D parallax background                                 ║
║  • IA avancée : formations, tirs prédictifs, escorte boss        ║
║  • Sons procéduraux, effets écran, options                       ║
║  • Scoreboard avancé (dates, stats par joueur)                   ║
╚══════════════════════════════════════════════════════════════════╝

Lancer  :  python game.py
Deps    :  pip install pygame
Réseau  :  Hôte -> choisir HEBERGER, Invité -> REJOINDRE + IP hôte
"""

# ===================================================================
# 1 - IMPORTS
# ===================================================================
import pygame, sys, json, os, math, random, socket, threading
import queue, struct, io, wave, time
from datetime import datetime
from typing   import List, Optional, Dict, Any

# ===================================================================
# 2 - CONSTANTES & CONFIG
# ===================================================================
SCREEN_W, SCREEN_H = 1200, 920
FPS       = 144
SCORE_FILE= "scores.json"
NET_PORT  = 55555
NET_TICK  = 20          # Hz envoi état réseau

# -- États ----------------------------------------------------------
S_MENU      = "menu"
S_OPTIONS   = "options"
S_LOBBY     = "lobby"
S_PLAYING   = "playing"
S_GAMEOVER  = "gameover"
S_SCOREINPUT= "scoreinput"
S_SCOREBOARD= "scoreboard"
S_CREDITS   = "credits"

# -- Couleurs -------------------------------------------------------
BLK = (  5,   8,  20)
WHT = (230, 235, 255)
GRY = ( 80,  90, 110)
DRK = ( 15,  18,  35)
C_P1   = ( 60, 200, 255)
C_P2   = (255, 120,  50)
C_BP   = (255, 255,  70)
C_BE   = (255,  60,  60)
C_E1   = (220,  55,  55)
C_E2   = (190,  55, 220)
C_E3   = ( 45, 210, 110)
C_E4   = (255, 170,  20)
C_BOSS = (255, 130,   0)
C_EXPL = (255, 150,  30)
C_POW  = ( 40, 255, 170)
C_SHD  = ( 70, 150, 255)
C_HUD  = ( 40, 200, 255)
C_UI   = ( 10,  14,  30)
C_GRID = ( 25,  45,  90)

# -- Config modifiable via Options ----------------------------------
CFG: Dict[str, Any] = {
    "vol_sfx":    0.6,
    "vol_music":  0.3,
    "difficulty": 1,    # 0=Facile  1=Normal  2=Difficile
    "fullscreen": False,
}
DIFF_LABELS = ["FACILE", "NORMAL", "DIFFICILE"]
DIFF_MULT   = [0.60, 1.00, 1.45]   # multiplicateur vitesse/PV ennemis


# ===================================================================
# 3 - UTILITAIRES
# ===================================================================
def draw_text(surf, txt, size, x, y, color=WHT, center=True, bold=True):
    font = pygame.font.SysFont("consolas", size, bold=bold)
    img  = font.render(txt, True, color)
    rect = img.get_rect()
    if center: rect.center  = (x, y)
    else:      rect.topleft = (x, y)
    surf.blit(img, rect)
    return rect

def glow(surf, color, pos, radius, alpha=90):
    if radius <= 2: return
    s = pygame.Surface((radius*4, radius*4), pygame.SRCALPHA)
    step = max(1, radius // 8)
    for r in range(radius, 0, -step):
        a = int(alpha * (1 - r/radius))
        pygame.draw.circle(s, (*color, min(255, a)), (radius*2, radius*2), r)
    surf.blit(s, (pos[0]-radius*2, pos[1]-radius*2),
              special_flags=pygame.BLEND_ADD)

def normalize(dx, dy):
    d = math.hypot(dx, dy)
    return (dx/d, dy/d) if d else (0.0, 0.0)

def clamp(v, lo, hi): return max(lo, min(hi, v))
def lerp(a, b, t): return a + (b-a)*t


# ===================================================================
# 4 - GESTIONNAIRE DE SONS (procédural, aucun asset requis)
# ===================================================================
class SoundManager:
    def __init__(self):
        self.sounds: Dict[str, Optional[pygame.mixer.Sound]] = {}
        self.enabled = False
        try:
            pygame.mixer.init(frequency=22050, size=-16, channels=1, buffer=512)
            self._gen_all()
            self.enabled = True
        except Exception:
            pass

    def _wav(self, freq, dur_ms, vol=0.5, wtype='sine', decay=True):
        sr = 22050
        n  = int(sr * dur_ms / 1000)
        out = []
        for i in range(n):
            t = i / sr
            if   wtype == 'sine':   s = math.sin(2*math.pi*freq*t)
            elif wtype == 'square': s = 1.0 if math.sin(2*math.pi*freq*t)>0 else -1.0
            elif wtype == 'noise':  s = random.uniform(-1, 1)
            elif wtype == 'saw':    s = 2*((t*freq)%1)-1
            else: s = 0.0
            if decay:
                env = (1-i/n)**0.5
            else:
                env = min(1.0, i/(n*0.05)) * max(0, (n-i)/(n*0.2))
            val = int(s * env * vol * 32767)
            out.append(struct.pack('<h', max(-32768, min(32767, val))))
        buf = io.BytesIO()
        with wave.open(buf, 'wb') as wf:
            wf.setnchannels(1); wf.setsampwidth(2)
            wf.setframerate(sr); wf.writeframes(b''.join(out))
        buf.seek(0)
        return pygame.mixer.Sound(buf)

    def _chord(self, freqs, dur_ms, vol=0.4):
        sr = 22050; n = int(sr * dur_ms / 1000)
        out = []
        for i in range(n):
            t   = i / sr
            s   = sum(math.sin(2*math.pi*f*t) for f in freqs) / len(freqs)
            env = (1-i/n)**0.7
            val = int(s * env * vol * 32767)
            out.append(struct.pack('<h', max(-32768, min(32767, val))))
        buf = io.BytesIO()
        with wave.open(buf, 'wb') as wf:
            wf.setnchannels(1); wf.setsampwidth(2)
            wf.setframerate(sr); wf.writeframes(b''.join(out))
        buf.seek(0)
        return pygame.mixer.Sound(buf)

    def _gen_all(self):
        defs = {
            "shoot"     : lambda: self._wav(880, 80,  0.25, 'square'),
            "shoot2"    : lambda: self._wav(660, 80,  0.25, 'square'),
            "hit"       : lambda: self._wav(200, 120, 0.40, 'noise'),
            "explode"   : lambda: self._wav(80,  350, 0.70, 'noise'),
            "explode_big": lambda: self._chord([60,90,120], 600, 0.8),
            "powerup"   : lambda: self._chord([523,659,784], 400, 0.5),
            "shield_up" : lambda: self._chord([440,660,880], 300, 0.4),
            "level_up"  : lambda: self._chord([523,659,784,1047], 600, 0.5),
            "boss_warn" : lambda: self._wav(110, 800, 0.60, 'saw'),
            "boss_die"  : lambda: self._chord([80,100,120,150], 1000, 0.9),
            "player_hit": lambda: self._chord([200,250], 250, 0.6),
            "bomb"      : lambda: self._wav(55,  500, 0.80, 'noise'),
            "menu_sel"  : lambda: self._wav(660, 80,  0.30, 'sine', False),
            "menu_mov"  : lambda: self._wav(440, 60,  0.20, 'sine', False),
        }
        for key, fn in defs.items():
            try: self.sounds[key] = fn()
            except Exception: self.sounds[key] = None

    def play(self, key, vol_override=None):
        if not self.enabled: return
        snd = self.sounds.get(key)
        if snd:
            v = vol_override if vol_override is not None else CFG["vol_sfx"]
            snd.set_volume(v)
            snd.play()

SFX = SoundManager()


# ===================================================================
# 5 - EFFETS ECRAN (shake, flash)
# ===================================================================
class ScreenFX:
    def __init__(self):
        self.shake_t   = 0
        self.shake_int = 0.0
        self.flash_t   = 0
        self.flash_col = (255,255,255)
        self.flash_a   = 0

    def shake(self, intensity=8, duration=12):
        self.shake_int = intensity
        self.shake_t   = duration

    def flash(self, color=(255,255,255), duration=8):
        self.flash_col = color
        self.flash_t   = duration
        self.flash_a   = 180

    def update(self):
        self.shake_t = max(0, self.shake_t-1)
        self.flash_t = max(0, self.flash_t-1)
        self.flash_a = max(0, self.flash_a-22)

    @property
    def offset(self):
        if self.shake_t <= 0: return (0, 0)
        i = self.shake_int * (self.shake_t/12)
        return (random.randint(-int(i), int(i)),
                random.randint(-int(i), int(i)))

    def draw(self, surf):
        if self.flash_a > 0:
            s = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
            s.fill((*self.flash_col, self.flash_a))
            surf.blit(s, (0,0))

FX = ScreenFX()


# ===================================================================
# 6 - FOND PSEUDO-3D (parallax + grille perspective)
# ===================================================================
class PseudoBG:
    def __init__(self):
        self.layers = [
            [{"x": random.randint(0,SCREEN_W), "y": random.randint(0,SCREEN_H),
              "r": 1, "br": random.randint(60,130)} for _ in range(80)],
            [{"x": random.randint(0,SCREEN_W), "y": random.randint(0,SCREEN_H),
              "r": 2, "br": random.randint(100,200)} for _ in range(40)],
            [{"x": random.randint(0,SCREEN_W), "y": random.randint(0,SCREEN_H),
              "r": 3, "br": random.randint(150,255)} for _ in range(16)],
        ]
        self.layer_spd = [0.3, 0.8, 1.8]
        self.grid_sc   = 0.0
        self.neb       = self._gen_neb()
        self.neb_y     = 0.0
        self.clouds    = [{"x": random.uniform(0,SCREEN_W),
                           "y": random.uniform(0,SCREEN_H),
                           "r": random.randint(22,58),
                           "a": random.randint(10,28)} for _ in range(8)]

    def _gen_neb(self):
        s = pygame.Surface((SCREEN_W, SCREEN_H//2), pygame.SRCALPHA)
        for _ in range(6):
            cx  = random.randint(60, SCREEN_W-60)
            cy  = random.randint(30, SCREEN_H//2-30)
            r   = random.randint(60, 160)
            col = random.choice([(80,0,120),(0,60,120),(0,100,80)])
            for dr in range(r, 0, -10):
                a = int(25*(1-dr/r))
                pygame.draw.circle(s, (*col, a), (cx, cy), dr)
        return s

    def update(self, spd=1.0):
        self.grid_sc = (self.grid_sc + 2.0*spd) % 60
        self.neb_y   = (self.neb_y   + 0.2*spd) % (SCREEN_H//2)
        for i, layer in enumerate(self.layers):
            for st in layer:
                st["y"] += self.layer_spd[i]*spd
                if st["y"] > SCREEN_H:
                    st["y"] = 0; st["x"] = random.randint(0,SCREEN_W)
        for c in self.clouds:
            c["y"] += 0.45*spd
            if c["y"] > SCREEN_H+80:
                c["y"] = -80; c["x"] = random.uniform(0,SCREEN_W)

    def draw(self, surf):
        # Dégradé ciel
        for y in range(0, SCREEN_H, 4):
            t   = y/SCREEN_H
            col = (int(5+t*10), int(8+t*20), int(20+t*40))
            pygame.draw.line(surf, col, (0,y), (SCREEN_W,y))

        # Nébuleuse
        surf.blit(self.neb, (0, int(self.neb_y)-SCREEN_H//2),
                  special_flags=pygame.BLEND_ADD)
        surf.blit(self.neb, (0, int(self.neb_y)),
                  special_flags=pygame.BLEND_ADD)

        # Grille perspective (bas d'écran)
        HOR = SCREEN_H*2//3
        VP  = SCREEN_W//2
        for row in range(10):
            yy = int(HOR + self.grid_sc + row*(SCREEN_H-HOR)//8)
            if yy > SCREEN_H: break
            t  = (yy-HOR)/(SCREEN_H-HOR)
            c  = int(15+t*40)
            pygame.draw.line(surf, (c, c+10, c+30), (0,yy), (SCREEN_W,yy))
        for ci in range(-7, 8):
            bx = VP + ci*58
            pygame.draw.line(surf, C_GRID, (VP, HOR), (bx, SCREEN_H), 1)

        # Etoiles
        for layer in self.layers:
            for st in layer:
                b = st["br"]
                pygame.draw.circle(surf, (b//4,b//4,b),
                                   (int(st["x"]),int(st["y"])), st["r"])

        # Nuages déco
        for c in self.clouds:
            s2 = pygame.Surface((c["r"]*4, c["r"]*2), pygame.SRCALPHA)
            for dr in (c["r"], int(c["r"]*0.7)):
                pygame.draw.ellipse(s2, (180,200,255,c["a"]),
                                    (s2.get_width()//2-dr, s2.get_height()//2-dr//2,
                                     dr*2, dr))
            surf.blit(s2, (int(c["x"])-s2.get_width()//2,
                           int(c["y"])-s2.get_height()//2))


# ===================================================================
# 7 - PARTICULES
# ===================================================================
class Particle:
    def __init__(self, x, y, color, spd=3, life=38, grav=0.0, trail=False):
        a = random.uniform(0, 2*math.pi)
        s = random.uniform(spd*0.4, spd*1.7)
        self.x, self.y = float(x), float(y)
        self.vx, self.vy = math.cos(a)*s, math.sin(a)*s
        self.color = color; self.life = life; self.age = 0
        self.r = random.randint(2,5); self.grav = grav; self.trail = trail
        self.hist: List = []

    def update(self):
        if self.trail: self.hist.append((int(self.x),int(self.y)))
        if len(self.hist) > 6: self.hist.pop(0)
        self.x += self.vx; self.y += self.vy
        self.vy += self.grav
        self.vx *= 0.91; self.vy *= 0.91
        self.age += 1

    def draw(self, surf):
        t = 1-self.age/self.life
        r = max(1, int(self.r*t))
        c = tuple(int(v*t) for v in self.color)
        if self.trail and len(self.hist)>1:
            pygame.draw.lines(surf, tuple(int(v*t*0.5) for v in self.color),
                              False, self.hist, 1)
        pygame.draw.circle(surf, c, (int(self.x),int(self.y)), r)

    @property
    def dead(self): return self.age >= self.life


def explode(lst, x, y, color=C_EXPL, n=28, spd=5):
    for _ in range(n):
        lst.append(Particle(x, y, color, spd=spd, life=45, grav=0.04))

def sparks(lst, x, y, color=WHT, n=10):
    for _ in range(n):
        lst.append(Particle(x, y, color, spd=8, life=22, trail=True))


# ===================================================================
# 8 - PROJECTILES
# ===================================================================
class Bullet:
    def __init__(self, x, y, vx, vy, color, w=4, h=14, dmg=1, owner='player'):
        self.x, self.y = float(x), float(y)
        self.vx, self.vy = float(vx), float(vy)
        self.color = color; self.w = w; self.h = h
        self.dmg = dmg; self.owner = owner; self.alive = True

    def update(self):
        self.x += self.vx; self.y += self.vy
        if self.y<-40 or self.y>SCREEN_H+40 or self.x<-40 or self.x>SCREEN_W+40:
            self.alive = False

    def draw(self, surf):
        rx = int(self.x)-self.w//2; ry = int(self.y)-self.h//2
        pygame.draw.rect(surf, self.color, (rx,ry,self.w,self.h), border_radius=3)
        glow(surf, self.color, (int(self.x),int(self.y)), 10, 55)

    def get_rect(self):
        return pygame.Rect(self.x-self.w//2, self.y-self.h//2, self.w, self.h)


class HomingBullet(Bullet):
    def __init__(self, x, y, vx, vy, target):
        super().__init__(x, y, vx, vy, (255,80,200), w=6, h=6, dmg=1, owner='enemy')
        self.target = target; self.turn = 0.015

    def update(self):
        if self.target and self.target.alive:
            dx = self.target.x - self.x
            dy = self.target.y - self.y
            nx, ny = normalize(dx, dy)
            spd = math.hypot(self.vx, self.vy)
            self.vx += (nx*spd-self.vx)*self.turn
            self.vy += (ny*spd-self.vy)*self.turn
        super().update()


# ===================================================================
# 9 - JOUEUR
# ===================================================================
class Player:
    MAX_HP   = 5
    SPEED    = 5.2
    SHOOT_CD = 11

    CONTROLS = [
        {"up": pygame.K_w, "down": pygame.K_s, "left": pygame.K_a,
         "right": pygame.K_d, "shoot": pygame.K_SPACE, "bomb": pygame.K_q},
        {"up": pygame.K_UP, "down": pygame.K_DOWN, "left": pygame.K_LEFT,
         "right": pygame.K_RIGHT, "shoot": pygame.K_RSHIFT, "bomb": pygame.K_RCTRL},
    ]

    def __init__(self, pid=0):
        self.pid   = pid
        self.color = C_P1 if pid == 0 else C_P2
        self.x     = SCREEN_W//4 + pid*(SCREEN_W//2)
        self.y     = float(SCREEN_H-110)
        self.hp    = self.MAX_HP
        self.shoot_timer  = 0
        self.invincible   = 0
        self.power        = 1
        self.shield_timer = 0
        self.tilt         = 0.0
        self.trail: List  = []
        self.bombs        = 3

    @property
    def alive(self): return self.hp > 0

    @property
    def shield_active(self): return self.shield_timer > 0

    def update(self, keys_or_dict):
        ctrl = self.CONTROLS[self.pid]
        if isinstance(keys_or_dict, dict):
            dx = keys_or_dict.get("dx", 0)
            dy = keys_or_dict.get("dy", 0)
        else:
            keys = keys_or_dict
            dx = int(keys[ctrl["right"]]) - int(keys[ctrl["left"]])
            dy = int(keys[ctrl["down"]])  - int(keys[ctrl["up"]])

        self.tilt += (dx*9-self.tilt)*0.18
        nx, ny = normalize(dx, dy)
        self.x = clamp(self.x+nx*self.SPEED, 28, SCREEN_W-28)
        self.y = clamp(self.y+ny*self.SPEED, 55, SCREEN_H-28)

        self.trail.append((int(self.x), int(self.y)))
        if len(self.trail) > 14: self.trail.pop(0)

        self.shoot_timer  = max(0, self.shoot_timer-1)
        self.invincible   = max(0, self.invincible-1)
        self.shield_timer = max(0, self.shield_timer-1)

    def shoot(self, bullets):
        if self.shoot_timer > 0: return
        y = self.y-26
        if self.power == 1:
            bullets.append(Bullet(self.x, y, 0, -15, C_BP, w=5, h=18, dmg=1))
        elif self.power == 2:
            bullets.append(Bullet(self.x-13, y, 0, -15, self.color, dmg=1))
            bullets.append(Bullet(self.x+13, y, 0, -15, self.color, dmg=1))
        else:
            bullets.append(Bullet(self.x, y, 0, -16, C_BP, w=6, h=20, dmg=2))
            bullets.append(Bullet(self.x-11, y, -1.8, -14, self.color, dmg=1))
            bullets.append(Bullet(self.x+11, y,  1.8, -14, self.color, dmg=1))
        self.shoot_timer = self.SHOOT_CD
        SFX.play("shoot" if self.pid==0 else "shoot2", 0.15)

    def take_damage(self, particles):
        if self.invincible > 0 or self.shield_active: return False
        self.hp -= 1
        self.invincible = 90
        FX.shake(10,16); FX.flash((255,0,0),6)
        explode(particles, self.x, self.y, self.color, n=20)
        SFX.play("player_hit")
        return True

    def draw(self, surf):
        x, y = int(self.x), int(self.y)
        t    = pygame.time.get_ticks()

        # Trainee
        if len(self.trail) > 2:
            for i in range(1, len(self.trail)):
                al = int(200*i/len(self.trail))
                c  = tuple(int(v*al/200) for v in self.color)
                r  = max(1, int(4*i/len(self.trail)))
                pygame.draw.circle(surf, c, self.trail[i], r)

        # Bouclier
        if self.shield_active:
            r  = 34+int(math.sin(t*0.008)*4)
            ss = pygame.Surface((r*4,r*4), pygame.SRCALPHA)
            pygame.draw.circle(ss, (*C_SHD,70), (r*2,r*2), r, 3)
            surf.blit(ss, (x-r*2,y-r*2))

        if self.invincible>0 and (self.invincible//6)%2==0: return

        # Flamme
        fl = 16+int(math.sin(t*0.022)*5)
        pygame.draw.polygon(surf, (255,110,0), [(x-7,y+22),(x+7,y+22),(x,y+22+fl)])
        pygame.draw.polygon(surf, (255,230,80),[(x-3,y+22),(x+3,y+22),(x,y+22+fl//2)])

        # Corps
        a = math.radians(self.tilt)
        body = [(0,-28),(-12,-6),(-15,18),(15,18),(12,-6)]
        def rot(px,py):
            return (int(x+px*math.cos(a)-py*math.sin(a)),
                    int(y+px*math.sin(a)+py*math.cos(a)))
        pts = [rot(px,py) for px,py in body]
        pygame.draw.polygon(surf, self.color, pts)
        pygame.draw.polygon(surf, WHT, pts, 2)

        # Ailes
        lw = [(x-15,y+4),(x-32,y+18),(x-12,y+18)]
        rw = [(x+15,y+4),(x+32,y+18),(x+12,y+18)]
        wc = tuple(int(v*0.55) for v in self.color)
        for w in [lw, rw]:
            pygame.draw.polygon(surf, wc, w)
            pygame.draw.polygon(surf, WHT, w, 1)

        pygame.draw.ellipse(surf, (180,230,255), (x-5,y-22,10,14))
        draw_text(surf, f"P{self.pid+1}", 11, x, y+6, WHT)
        glow(surf, self.color, (x,y), 28, 55)

    def get_rect(self):
        return pygame.Rect(self.x-15, self.y-22, 30, 40)


# ===================================================================
# 10 - ENNEMIS + IA AVANCEE
# ===================================================================
class EnemyBase:
    SHOOT_CD = 88
    RADIUS   = 16

    def __init__(self, x, y, hp, spd, color, pts):
        self.x, self.y = float(x), float(y)
        self.hp = self.max_hp = hp
        self.speed    = spd * DIFF_MULT[CFG["difficulty"]]
        self.color    = color; self.points = pts
        self.alive    = True
        self.shoot_timer = random.randint(20, self.SHOOT_CD)
        self.age      = 0

    def _nearest(self, players):
        ap = [p for p in players if p.alive]
        if not ap: return None
        return min(ap, key=lambda p: math.hypot(p.x-self.x,p.y-self.y))

    def update(self, players, bullets):
        self.y += self.speed; self.age += 1
        if self.y > SCREEN_H+80: self.alive = False
        self.shoot_timer -= 1
        if self.shoot_timer <= 0:
            self._shoot(players, bullets)
            self.shoot_timer = self.SHOOT_CD

    def _shoot(self, players, bullets):
        bullets.append(Bullet(self.x, self.y+18, 0, 6, C_BE, w=5, h=12, owner='enemy'))

    def take_hit(self, dmg, particles):
        self.hp -= dmg
        sparks(particles, self.x, self.y, self.color)
        if self.hp <= 0:
            self.alive = False
            explode(particles, self.x, self.y, self.color, n=28, spd=5)
            FX.shake(5,8); SFX.play("explode")
            return True
        return False

    def _draw_body(self, surf):
        x, y = int(self.x), int(self.y)
        body = [(0,20),(-11,4),(-13,-12),(13,-12),(11,4)]
        pts  = [(x+px,y+py) for px,py in body]
        pygame.draw.polygon(surf, self.color, pts)
        pygame.draw.polygon(surf, WHT, pts, 1)
        lw = [(x-13,y-2),(x-26,y+10),(x-11,y+16)]
        rw = [(x+13,y-2),(x+26,y+10),(x+11,y+16)]
        dk = tuple(max(0,v-50) for v in self.color)
        for w in [lw,rw]: pygame.draw.polygon(surf, dk, w)
        pygame.draw.circle(surf, (255,130,0), (x,y-4), 4)
        glow(surf, self.color, (x,y), 20, 55)

    def draw(self, surf):
        self._draw_body(surf)
        if 0 < self.hp < self.max_hp:
            bw,bh=34,5; bx=int(self.x)-bw//2; by=int(self.y)-self.RADIUS-10
            filled=max(0, int(bw*self.hp/self.max_hp))
            pygame.draw.rect(surf, GRY, (bx,by,bw,bh))
            if filled > 0:
                pygame.draw.rect(surf, C_POW, (bx,by,filled,bh))

    def get_rect(self):
        return pygame.Rect(self.x-13, self.y-12, 26, 32)


class ZigzagEnemy(EnemyBase):
    SHOOT_CD = 65
    def __init__(self, x, y, lv):
        dm = DIFF_MULT[CFG["difficulty"]]
        super().__init__(x, y, int(2*dm), 2.0+lv*0.12, C_E2, 20+lv*2)
        self.amp=random.uniform(55,110); self.freq=random.uniform(0.035,0.065)
        self.base_x=float(x)
    def update(self, players, bullets):
        self.y+=self.speed; self.x=self.base_x+self.amp*math.sin(self.age*self.freq)
        self.age+=1
        if self.y>SCREEN_H+80: self.alive=False
        self.shoot_timer-=1
        if self.shoot_timer<=0:
            self._shoot(players,bullets); self.shoot_timer=self.SHOOT_CD
    def _draw_body(self, surf):
        x,y=int(self.x),int(self.y)
        pts=[(x,y+20),(x-15,y-12),(x+15,y-12)]
        pygame.draw.polygon(surf,self.color,pts); pygame.draw.polygon(surf,WHT,pts,2)
        pygame.draw.circle(surf,(255,80,255),(x,y),7); glow(surf,self.color,(x,y),20,65)


class DiverEnemy(EnemyBase):
    SHOOT_CD = 9999
    def __init__(self, x, y, px, py, lv):
        dm=DIFF_MULT[CFG["difficulty"]]
        super().__init__(x,y,int(3*dm),0,C_E3,30+lv*3)
        spd=(3.8+lv*0.2)*dm; dx,dy=normalize(px-x,py-y)
        self.vx,self.vy=dx*spd,max(dy*spd,2.5)
    def update(self, players, bullets):
        self.x+=self.vx; self.y+=self.vy; self.age+=1
        if self.y>SCREEN_H+80 or self.x<-80 or self.x>SCREEN_W+80: self.alive=False
    def _draw_body(self, surf):
        x,y=int(self.x),int(self.y)
        angle=math.atan2(self.vy,self.vx)-math.pi/2
        body=[(0,-18),(-11,10),(11,10)]; pts=[]
        for px2,py2 in body:
            pts.append((int(x+px2*math.cos(angle)-py2*math.sin(angle)),
                        int(y+px2*math.sin(angle)+py2*math.cos(angle))))
        pygame.draw.polygon(surf,self.color,pts); pygame.draw.polygon(surf,WHT,pts,2)
        glow(surf,self.color,(x,y),18,65)


class PredictorEnemy(EnemyBase):
    """Tir predictif : vise la future position du joueur."""
    SHOOT_CD = 55
    def __init__(self, x, y, lv):
        dm=DIFF_MULT[CFG["difficulty"]]
        super().__init__(x,y,int(4*dm),1.4+lv*0.1,C_E4,40+lv*4)
    def _shoot(self, players, bullets):
        target=self._nearest(players)
        if not target: return
        bspd=7.0
        lead_t=math.hypot(target.x-self.x,target.y-self.y)/bspd
        px2=target.x; py2=target.y+bspd*lead_t   # estimation simple
        dx,dy=normalize(px2-self.x,py2-self.y)
        bullets.append(Bullet(self.x,self.y+16,dx*bspd,dy*bspd,
                               C_BE,w=5,h=12,owner='enemy',dmg=1))
    def _draw_body(self, surf):
        x,y=int(self.x),int(self.y)
        body=[(0,20),(-14,2),(-10,-14),(10,-14),(14,2)]
        pts=[(x+px2,y+py2) for px2,py2 in body]
        pygame.draw.polygon(surf,self.color,pts); pygame.draw.polygon(surf,WHT,pts,2)
        pygame.draw.polygon(surf,(255,255,0),[(x,y-16),(x-5,y-6),(x+5,y-6)])
        glow(surf,self.color,(x,y),22,70)


class KamikazeEnemy(EnemyBase):
    """Fonce en corrigeant sa trajectoire vers le joueur."""
    SHOOT_CD = 9999
    def __init__(self, x, y, px, py, lv):
        dm=DIFF_MULT[CFG["difficulty"]]
        super().__init__(x,y,1,0,(255,180,0),15+lv*2)
        spd=(5.0+lv*0.3)*dm; dx,dy=normalize(px-x,py-y)
        self.vx,self.vy=dx*spd,max(dy*spd,3.0); self.age_cap=160
    def update(self, players, bullets):
        if self.age < self.age_cap:
            target=self._nearest(players)
            if target:
                dx,dy=normalize(target.x-self.x,target.y-self.y)
                spd=math.hypot(self.vx,self.vy)
                self.vx=lerp(self.vx,dx*spd,0.03)
                self.vy=lerp(self.vy,dy*spd,0.03)
        self.x+=self.vx; self.y+=self.vy; self.age+=1
        if self.y>SCREEN_H+80 or self.x<-80 or self.x>SCREEN_W+80: self.alive=False
    def _draw_body(self, surf):
        x,y=int(self.x),int(self.y)
        angle=math.atan2(self.vy,self.vx)-math.pi/2; pts=[]
        for px2,py2 in [(0,-16),(-9,10),(9,10)]:
            pts.append((int(x+px2*math.cos(angle)-py2*math.sin(angle)),
                        int(y+px2*math.sin(angle)+py2*math.cos(angle))))
        fx2=x+math.cos(angle+math.pi)*18; fy2=y+math.sin(angle+math.pi)*18
        pygame.draw.circle(surf,(255,100,0),(int(fx2),int(fy2)),8)
        pygame.draw.polygon(surf,self.color,pts); pygame.draw.polygon(surf,WHT,pts,2)
        glow(surf,self.color,(x,y),18,80)


# ===================================================================
# 11 - GESTIONNAIRE DE FORMATIONS
# ===================================================================
class FormationMgr:
    TYPES = ["v_form","line","pincer","spiral","escort_squad","swarm"]

    def gen(self, level, players) -> List[EnemyBase]:
        kind = random.choice(self.TYPES)
        dm   = DIFF_MULT[CFG["difficulty"]]
        hp0  = max(1, int((1+level*0.4)*dm))
        spd0 = 1.5+level*0.1
        out: List[EnemyBase] = []

        if kind == "v_form":
            cx=SCREEN_W//2
            for i in range(-3,4):
                out.append(EnemyBase(cx+i*55,-40-abs(i)*28,hp0,spd0,C_E1,12+level*2))
        elif kind == "line":
            for i in range(6):
                out.append(EnemyBase(60+i*110,-30,hp0,spd0+0.3,C_E2,14+level*2))
        elif kind == "pincer":
            for i in range(3):
                out.append(ZigzagEnemy(80+i*50, -40-i*20, level))
                out.append(ZigzagEnemy(SCREEN_W-80-i*50,-40-i*20,level))
        elif kind == "spiral":
            for i in range(8):
                a=i*(2*math.pi/8)
                x=SCREEN_W//2+math.cos(a)*220; y=-50-i*18
                p=players[0] if players else None
                out.append(DiverEnemy(x,y,p.x if p else SCREEN_W//2,
                                      p.y if p else SCREEN_H//2,level))
        elif kind == "escort_squad":
            cx=SCREEN_W//2
            out.append(PredictorEnemy(cx,-60,level))
            for dx in [-70,70,-130,130]:
                out.append(EnemyBase(cx+dx,-80,hp0,spd0,C_E1,10))
        elif kind == "swarm":
            p=players[0] if players else None
            px=p.x if p else SCREEN_W//2; py=p.y if p else SCREEN_H//2
            for _ in range(6+level//2):
                x=random.randint(40,SCREEN_W-40); y=random.randint(-120,-40)
                out.append(KamikazeEnemy(x,y,px,py,level))
        return out


# ===================================================================
# 12 - BOSS (multi-phases, drones, rage)
# ===================================================================
class Boss:
    BASE_HP = 65
    POINTS  = 600

    def __init__(self, wnum):
        self.wave    = wnum
        self.x       = float(SCREEN_W//2)
        self.y       = -90.0
        self.hp = self.max_hp = self.BASE_HP + wnum*15
        self.alive   = True; self.age = 0; self.phase = 0
        self.vx      = 1.8; self.shoot_t = 80; self.drone_t = 200
        self.drones: List[EnemyBase] = []
        self.POINTS  = self.POINTS + wnum*120
        self.rage    = False; self.shield = 0

    def update(self, players, bullets, particles):
        self.age += 1
        if self.phase == 0:
            self.y = min(120.0, self.y+1.5)
            if self.y >= 120: self.phase = 1
            return
        if self.hp < self.max_hp*0.30 and not self.rage:
            self.rage = True
            FX.shake(12,30); FX.flash((255,100,0),12)
            SFX.play("boss_warn")
        spd=(1.8+self.wave*0.2)*(1.6 if self.rage else 1.0)
        self.x += self.vx*spd
        if self.x>SCREEN_W-90 or self.x<90: self.vx *= -1
        self.y = 120+math.sin(self.age*0.018)*30
        self.shoot_t -= 1
        if self.shoot_t <= 0:
            self._shoot(players, bullets)
            self.shoot_t = max(18, 70-self.age//80) if not self.rage else 12
        self.drone_t -= 1
        if self.drone_t<=0 and len(self.drones)<4:
            self._spawn_drone(particles); self.drone_t=160
        self.drones=[d for d in self.drones if d.alive]
        for d in self.drones: d.update(players,bullets)
        if self.shield>0: self.shield -= 1
        if self.age%300==0 and self.wave>=2: self.shield=90

    def _shoot(self, players, bullets):
        alive_p=[p for p in players if p.alive]
        target=min(alive_p,key=lambda p:math.hypot(p.x-self.x,p.y-self.y)) if alive_p else None
        x,y=self.x,self.y+60
        for deg in range(-40,41,20):
            a=math.radians(deg+90); spd=5.5+self.wave*0.3
            bullets.append(Bullet(x,y,math.cos(a)*spd,math.sin(a)*spd,
                                   C_BE,w=6,h=6,owner='enemy'))
        if (self.wave>=2 or self.rage) and target:
            bullets.append(HomingBullet(x,y,0,4,target))
        if self.rage:
            for sign in [-1,1]:
                bullets.append(Bullet(x,y,sign*6,2,(255,50,50),w=7,h=7,owner='enemy'))

    def _spawn_drone(self, particles):
        dx=random.choice([-1,1])*random.randint(60,100)
        d=EnemyBase(self.x+dx,self.y+20,int(3*DIFF_MULT[CFG["difficulty"]]),
                    1.2,(200,100,0),40)
        d.SHOOT_CD=50; self.drones.append(d)
        explode(particles,d.x,d.y,(200,100,0),n=12)

    def take_hit(self, dmg, particles):
        if self.shield>0: return False
        self.hp -= dmg
        sparks(particles,self.x+random.randint(-40,40),self.y,C_BOSS)
        if self.hp<=0:
            self.alive=False
            for _ in range(8):
                explode(particles,self.x+random.randint(-60,60),
                        self.y+random.randint(-40,40),C_BOSS,n=35,spd=7)
            FX.shake(20,40); FX.flash((255,200,0),18); SFX.play("boss_die")
            return True
        return False

    def draw(self, surf):
        x,y=int(self.x),int(self.y)
        if self.shield>0:
            r=80+int(math.sin(self.age*0.1)*6)
            ss=pygame.Surface((r*4,r*4),pygame.SRCALPHA)
            al=int(100*self.shield/90)
            pygame.draw.circle(ss,(*C_SHD,al),(r*2,r*2),r,4)
            surf.blit(ss,(x-r*2,y-r*2))
        if self.rage: glow(surf,(255,50,0),(x,y),100,80)
        col=C_BOSS if not self.rage else (255,60,0)
        body=[(-50,-30),(-62,4),(-50,44),(50,44),(62,4),(50,-30)]
        pts=[(x+px2,y+py2) for px2,py2 in body]
        pygame.draw.polygon(surf,col,pts); pygame.draw.polygon(surf,WHT,pts,2)
        lw=[(x-50,y),(x-100,y+35),(x-50,y+44)]
        rw=[(x+50,y),(x+100,y+35),(x+50,y+44)]
        dc=tuple(max(0,v-60) for v in col)
        for w in [lw,rw]: pygame.draw.polygon(surf,dc,w)
        for cx2 in [-28,0,28]:
            pygame.draw.rect(surf,(40,40,55),(x+cx2-5,y+42,10,22),border_radius=3)
        pygame.draw.ellipse(surf,(20,20,30),(x-22,y-22,44,30))
        ec=(255,60,60) if self.rage else (0,200,255)
        pygame.draw.ellipse(surf,ec,(x-14,y-18,12,10))
        pygame.draw.ellipse(surf,ec,(x+2, y-18,12,10))
        glow(surf,col,(x,y),70,75)
        for d in self.drones: d.draw(surf)
        # Barre vie boss
        bw=SCREEN_W-80; bh=20; bx=40; by=SCREEN_H-38
        pygame.draw.rect(surf,DRK,(bx-2,by-2,bw+4,bh+4),border_radius=7)
        pygame.draw.rect(surf,GRY,(bx,by,bw,bh),border_radius=6)
        filled=int(bw*max(0,self.hp)/self.max_hp)
        if filled > 0:
            r2=int(255*(1-self.hp/self.max_hp)); g2=int(255*self.hp/self.max_hp)
            br = min(6, filled//2, bh//2)
            pygame.draw.rect(surf,(r2,g2,0),(bx,by,filled,bh),border_radius=max(0,br))
        draw_text(surf,f"BOSS  {self.hp}/{self.max_hp}",14,SCREEN_W//2,by+9,WHT)

    def get_rect(self):
        return pygame.Rect(self.x-55,self.y-28,110,72)


# ===================================================================
# 13 - POWER-UPS
# ===================================================================
POW_COLORS  = {"weapon":(40,255,170),"shield":(70,150,255),
               "life":(255,80,80),"bomb":(255,180,0),"speed":(255,230,80)}
POW_LABELS  = {"weapon":"W","shield":"S","life":"H","bomb":"B","speed":"F"}
POW_WEIGHTS = [0.30,0.22,0.20,0.15,0.13]

class PowerUp:
    RADIUS = 13
    def __init__(self, x, y):
        self.x,self.y=float(x),float(y)
        self.kind=random.choices(list(POW_COLORS.keys()),weights=POW_WEIGHTS)[0]
        self.color=POW_COLORS[self.kind]; self.label=POW_LABELS[self.kind]
        self.alive=True; self.age=0; self.vy=1.5
    def update(self):
        self.y+=self.vy; self.age+=1
        if self.y>SCREEN_H+40: self.alive=False
    def draw(self, surf):
        t=self.age*0.05; r=int(self.RADIUS+math.sin(t)*3)
        x,y=int(self.x),int(self.y)
        glow(surf,self.color,(x,y),r+12,100)
        pygame.draw.circle(surf,self.color,(x,y),r)
        pygame.draw.circle(surf,WHT,(x,y),r,2)
        draw_text(surf,self.label,15,x,y,WHT)
    def get_rect(self):
        return pygame.Rect(self.x-self.RADIUS,self.y-self.RADIUS,
                           self.RADIUS*2,self.RADIUS*2)


# ===================================================================
# 14 - BOMBE ECRAN
# ===================================================================
class BombFX:
    def __init__(self): self.t=0; self.dur=45
    def trigger(self): self.t=self.dur; SFX.play("bomb")
    def update(self):  self.t=max(0,self.t-1)
    def draw(self, surf):
        if self.t<=0: return
        a=int(200*self.t/self.dur)
        s=pygame.Surface(surf.get_size(),pygame.SRCALPHA)
        s.fill((255,210,0,a)); surf.blit(s,(0,0))
    @property
    def active(self): return self.t>0


# ===================================================================
# 15 - SCOREBOARD AVANCE
# ===================================================================
class Scoreboard:
    def __init__(self):
        self.entries: List[dict] = []
        self.load()

    def load(self):
        if os.path.exists(SCORE_FILE):
            try:
                with open(SCORE_FILE) as f:
                    raw = json.load(f)
                if isinstance(raw, dict):
                    self.entries = raw.get("scores", [])
                elif isinstance(raw, list):
                    self.entries = raw
                else:
                    self.entries = []
                # Garantir que chaque entrée a les clés obligatoires
                cleaned = []
                for e in self.entries:
                    if isinstance(e, dict) and "pseudo" in e and "score" in e:
                        e.setdefault("kills", 0)
                        e.setdefault("level", 1)
                        e.setdefault("mode",  "?")
                        e.setdefault("date",  "")
                        e.setdefault("diff",  "?")
                        cleaned.append(e)
                self.entries = cleaned
            except Exception:
                self.entries = []

    def save(self):
        try:
            with open(SCORE_FILE,"w") as f:
                json.dump({"scores":self.entries},f,indent=2)
        except Exception:
            pass

    def add(self,pseudo,score,kills,level,mode="solo"):
        e={"pseudo":pseudo[:14],"score":score,"kills":kills,
           "level":level,"mode":mode,
           "date":datetime.now().strftime("%d/%m/%Y %H:%M"),
           "diff":DIFF_LABELS[CFG["difficulty"]]}
        self.entries.append(e)
        self.entries.sort(key=lambda x:x["score"],reverse=True)
        self.entries=self.entries[:10]
        self.save()

    def top10(self): return self.entries[:10]


# ===================================================================
# 16 - GESTIONNAIRE RESEAU (TCP + threads)
# ===================================================================
class NetworkManager:
    def __init__(self):
        self.mode      = None
        self.sock      = None
        self.conn      = None
        self.connected = False
        self.recv_q    = queue.Queue()
        self.local_ip  = self._get_ip()

    def _get_ip(self):
        try:
            s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
            s.connect(("8.8.8.8",80)); ip=s.getsockname()[0]; s.close(); return ip
        except Exception: return "127.0.0.1"

    def host(self,port=NET_PORT):
        self.mode='host'
        try:
            self.sock=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
            self.sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
            self.sock.settimeout(60); self.sock.bind(('',port)); self.sock.listen(1)
            threading.Thread(target=self._accept,daemon=True).start()
            return True
        except Exception: return False

    def _accept(self):
        try:
            self.conn,_=self.sock.accept(); self.conn.settimeout(10)
            self.connected=True
            threading.Thread(target=self._recv_loop,args=(self.conn,),daemon=True).start()
        except Exception: pass

    def connect(self,ip,port=NET_PORT):
        self.mode='client'
        try:
            self.sock=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
            self.sock.settimeout(10); self.sock.connect((ip,port))
            self.sock.settimeout(5); self.connected=True
            threading.Thread(target=self._recv_loop,args=(self.sock,),daemon=True).start()
            return True
        except Exception: return False

    def _recv_loop(self,sock):
        buf=b''
        while self.connected:
            try:
                data=sock.recv(8192)
                if not data: break
                buf+=data
                while b'\n' in buf:
                    line,buf=buf.split(b'\n',1)
                    try: self.recv_q.put(json.loads(line.decode()))
                    except Exception: pass
            except Exception: break
        self.connected=False

    def send(self,data:dict):
        if not self.connected: return
        target=self.conn if self.mode=='host' else self.sock
        try: target.sendall(json.dumps(data).encode()+b'\n')
        except Exception: self.connected=False

    def recv_all(self):
        msgs=[]
        while not self.recv_q.empty():
            try: msgs.append(self.recv_q.get_nowait())
            except Exception: break
        return msgs

    def close(self):
        self.connected=False
        for s in [self.conn,self.sock]:
            if s:
                try: s.close()
                except Exception: pass

NET = NetworkManager()


# ===================================================================
# 17 - HUD
# ===================================================================
def draw_hud(surf, players, score, level, kills, boss_active, mode):
    pygame.draw.rect(surf, C_UI, (0,0,SCREEN_W,52))
    pygame.draw.line(surf, C_HUD, (0,52),(SCREEN_W,52),2)
    draw_text(surf,f"SCORE {score:08d}",19,115,26,C_BP)
    draw_text(surf,f"LEVEL {level}",19,SCREEN_W//2,26,C_HUD)
    draw_text(surf,f"KILLS {kills}",19,SCREEN_W-115,26,C_POW)

    for pi,p in enumerate(players):
        base_y=SCREEN_H-26; sx=12+pi*(SCREEN_W//2)
        for i in range(Player.MAX_HP):
            c=p.color if i<p.hp else GRY
            px2=sx+i*24
            pygame.draw.polygon(surf,c,[(px2+6,base_y),(px2,base_y+13),(px2+12,base_y+13)])
        pw_lbl={1:"1",2:"2",3:"3"}.get(p.power,"?")
        draw_text(surf,f"P{pi+1} PWR{pw_lbl}",14,sx+140,base_y+6,p.color,center=False)
        for bi in range(max(0, p.bombs)):
            pygame.draw.circle(surf,(255,180,0),(sx+200+bi*18,base_y+6),7)

    if players:
        p0 = players[0]
        bw_total = 80
        # Fond de la barre (toujours visible)
        pygame.draw.rect(surf,GRY,(SCREEN_W//2-40,SCREEN_H-14,bw_total,8),border_radius=3)
        if p0.shoot_timer > 0:
            ratio = 1.0 - p0.shoot_timer / max(1, Player.SHOOT_CD)
            bw = max(0, int(ratio * bw_total))
            if bw >= 6:
                pygame.draw.rect(surf,C_BP,(SCREEN_W//2-40,SCREEN_H-14,bw,8),border_radius=3)
            elif bw > 0:
                pygame.draw.rect(surf,C_BP,(SCREEN_W//2-40,SCREEN_H-14,bw,8))

    if mode in ("host","client"):
        col=C_POW if NET.connected else (255,80,80)
        lbl="NET OK" if NET.connected else "DECONNECTE"
        draw_text(surf,lbl,13,SCREEN_W-50,SCREEN_H-22,col)


# ===================================================================
# 18 - ECRANS UI
# ===================================================================

# -- Menu -----------------------------------------------------------
class MenuScreen:
    ITEMS=["SOLO","CO-OP LOCAL","HEBERGER","REJOINDRE",
           "OPTIONS","SCORES","CREDITS","QUITTER"]
    def __init__(self): self.sel=0; self.t=0; self._rects=[]

    def handle(self,ev)->Optional[str]:
        if ev.type==pygame.KEYDOWN:
            if ev.key in(pygame.K_UP,pygame.K_w):
                self.sel=(self.sel-1)%len(self.ITEMS); SFX.play("menu_mov")
            elif ev.key in(pygame.K_DOWN,pygame.K_s):
                self.sel=(self.sel+1)%len(self.ITEMS); SFX.play("menu_mov")
            elif ev.key==pygame.K_RETURN:
                SFX.play("menu_sel"); return self.ITEMS[self.sel]
        if ev.type==pygame.MOUSEBUTTONDOWN:
            for i,r in enumerate(self._rects):
                if r.collidepoint(ev.pos):
                    SFX.play("menu_sel"); return self.ITEMS[i]
        if ev.type==pygame.MOUSEMOTION:
            for i,r in enumerate(self._rects):
                if r.collidepoint(ev.pos) and i!=self.sel:
                    self.sel=i; SFX.play("menu_mov")
        return None

    def draw(self, surf, bg):
        self.t+=1; bg.update(0.3); bg.draw(surf)
        ty=185; osc=int(math.sin(self.t*0.035)*5)
        glow(surf,C_P1,(SCREEN_W//2,ty+osc),200,45)
        draw_text(surf,"AIRCRAFT",72,SCREEN_W//2-110,ty+osc,C_P1)
        draw_text(surf,"WAR 2D",  72,SCREEN_W//2+90, ty+osc,C_BP)
        draw_text(surf,"EDITION DELUXE  -  TOUS LES BONUS",16,SCREEN_W//2,ty+70,GRY)
        self._rects=[]
        for i,label in enumerate(self.ITEMS):
            y=330+i*58; sel=(i==self.sel)
            if sel: glow(surf,C_HUD,(SCREEN_W//2,y),160,38)
            r=draw_text(surf,(">> " if sel else "   ")+label,28,
                        SCREEN_W//2,y,C_BP if sel else WHT)
            self._rects.append(r)
        draw_text(surf,f"Difficulte : {DIFF_LABELS[CFG['difficulty']]}",
                  16,SCREEN_W//2,SCREEN_H-40,C_POW)
        draw_text(surf,"Fleches/WASD  ENTREE / Souris",15,SCREEN_W//2,SCREEN_H-20,GRY)


# -- Options --------------------------------------------------------
class OptionsScreen:
    OPTS=[
        ("Volume SFX",    "vol_sfx",    "float",(0.0,1.0,0.1)),
        ("Difficulte",    "difficulty", "cycle",["FACILE","NORMAL","DIFFICILE"]),
        ("RETOUR",         None,        "action",None),
    ]
    def __init__(self): self.sel=0; self.t=0

    def handle(self,ev)->Optional[str]:
        if ev.type==pygame.KEYDOWN:
            if ev.key in(pygame.K_UP,pygame.K_w):
                self.sel=(self.sel-1)%len(self.OPTS); SFX.play("menu_mov")
            elif ev.key in(pygame.K_DOWN,pygame.K_s):
                self.sel=(self.sel+1)%len(self.OPTS); SFX.play("menu_mov")
            elif ev.key in(pygame.K_RETURN,pygame.K_SPACE): return self._act()
            elif ev.key==pygame.K_LEFT:  return self._chg(-1)
            elif ev.key==pygame.K_RIGHT: return self._chg(1)
            elif ev.key==pygame.K_ESCAPE: return "BACK"
        return None

    def _act(self)->Optional[str]:
        _,key,kind,_=self.OPTS[self.sel]
        if kind=="action": return "BACK"
        return self._chg(1)

    def _chg(self,d)->Optional[str]:
        _,key,kind,meta=self.OPTS[self.sel]
        if kind=="action": return "BACK"
        if kind=="float":
            lo,hi,step=meta; CFG[key]=round(clamp(CFG[key]+d*step,lo,hi),1)
        elif kind=="cycle":
            CFG[key]=(CFG[key]+d)%len(meta)
        SFX.play("menu_mov"); return None

    def draw(self, surf):
        surf.fill(BLK)
        draw_text(surf,"OPTIONS",52,SCREEN_W//2,80,C_HUD)
        pygame.draw.line(surf,C_HUD,(80,115),(SCREEN_W-80,115),1)
        for i,(label,key,kind,meta) in enumerate(self.OPTS):
            y=165+i*80; sel=(i==self.sel)
            if sel: glow(surf,C_HUD,(SCREEN_W//2,y),180,35)
            c=C_BP if sel else WHT
            if kind=="action":
                draw_text(surf,label,28,SCREEN_W//2,y,c)
            elif kind=="float":
                val=CFG[key]; bars=int(val*10)
                bar="I"*bars+" "*(10-bars)
                draw_text(surf,f"{label}  [{bar}]  {int(val*100)}%",22,SCREEN_W//2,y,c)
            elif kind=="cycle":
                draw_text(surf,f"{label}  <  {meta[CFG[key]]}  >",24,SCREEN_W//2,y,c)
        draw_text(surf,"< > modifier  ECHAP retour",15,SCREEN_W//2,SCREEN_H-30,GRY)


# -- Lobby réseau ---------------------------------------------------
class LobbyScreen:
    def __init__(self, is_host:bool):
        self.is_host=is_host; self.ip_input=""; self.t=0
        self.connected=False; self.error=""
        if is_host:
            ok=NET.host()
            self.status=f"Votre IP : {NET.local_ip}  |  En attente..." if ok \
                        else "ERREUR : impossible d'ouvrir le port"
        else:
            self.status="Saisir l'IP de l'hote puis ENTREE"

    def handle(self,ev)->Optional[str]:
        if ev.type==pygame.KEYDOWN:
            if ev.key==pygame.K_ESCAPE: return "BACK"
            if not self.is_host:
                if ev.key==pygame.K_RETURN and self.ip_input.strip():
                    ok=NET.connect(self.ip_input.strip())
                    if ok: self.status=f"Connecte !"; self.connected=True
                    else:  self.error=f"Impossible de joindre {self.ip_input}"
                elif ev.key==pygame.K_BACKSPACE:
                    self.ip_input=self.ip_input[:-1]
                elif ev.unicode.isprintable() and len(self.ip_input)<20:
                    self.ip_input+=ev.unicode
        return None

    def update(self):
        self.t+=1
        if self.is_host and NET.connected and not self.connected:
            self.connected=True; self.status="Joueur connecte ! Lancement..."

    def ready(self): return self.connected

    def draw(self, surf):
        surf.fill(BLK)
        draw_text(surf,"MULTIJOUEUR RESEAU",40,SCREEN_W//2,100,C_HUD)
        draw_text(surf,"HOTE" if self.is_host else "CLIENT",28,SCREEN_W//2,148,C_BP)
        if self.is_host:
            draw_text(surf,self.status,22,SCREEN_W//2,280,C_POW)
            anim="."*(1+(self.t//25)%3)
            draw_text(surf,f"Attente{anim}",20,SCREEN_W//2,330,GRY)
        else:
            draw_text(surf,"IP de l'hote :",22,SCREEN_W//2,260,WHT)
            bx,by,bw,bh=SCREEN_W//2-160,288,320,52
            pygame.draw.rect(surf,DRK,(bx,by,bw,bh),border_radius=8)
            pygame.draw.rect(surf,C_HUD,(bx,by,bw,bh),2,border_radius=8)
            cur="_" if (pygame.time.get_ticks()//500)%2==0 else ""
            draw_text(surf,self.ip_input+cur,30,SCREEN_W//2,by+bh//2,C_BP)
            draw_text(surf,self.status,18,SCREEN_W//2,368,C_POW)
        if self.error:
            draw_text(surf,f"!! {self.error}",18,SCREEN_W//2,420,(255,80,80))
        if self.connected:
            draw_text(surf,"CONNECTE – Lancement...",22,SCREEN_W//2,480,C_POW)
        draw_text(surf,"ECHAP pour annuler",16,SCREEN_W//2,SCREEN_H-30,GRY)


# -- Saisie pseudo --------------------------------------------------
class ScoreInput:
    def __init__(self,score,kills,level,mode):
        self.score=score; self.kills=kills; self.level=level
        self.mode=mode; self.pseudo=""; self.done=False
    def handle(self,ev):
        if ev.type==pygame.KEYDOWN:
            if ev.key==pygame.K_RETURN and self.pseudo.strip(): self.done=True
            elif ev.key==pygame.K_BACKSPACE: self.pseudo=self.pseudo[:-1]
            elif len(self.pseudo)<14 and ev.unicode.isprintable(): self.pseudo+=ev.unicode
    def draw(self,surf):
        surf.fill(BLK)
        draw_text(surf,"MISSION TERMINEE",50,SCREEN_W//2,140,(255,70,70))
        draw_text(surf,f"Score    {self.score:,}",28,SCREEN_W//2,240,C_BP)
        draw_text(surf,f"Victimes {self.kills}",22,SCREEN_W//2,285,C_POW)
        draw_text(surf,f"Vague    {self.level}",22,SCREEN_W//2,322,C_HUD)
        draw_text(surf,f"Mode     {self.mode}",20,SCREEN_W//2,358,GRY)
        draw_text(surf,"Entrez votre pseudo :",26,SCREEN_W//2,415,WHT)
        bx,by,bw,bh=SCREEN_W//2-165,448,330,54
        pygame.draw.rect(surf,DRK,(bx,by,bw,bh),border_radius=8)
        pygame.draw.rect(surf,C_HUD,(bx,by,bw,bh),2,border_radius=8)
        cur="_" if (pygame.time.get_ticks()//500)%2==0 else ""
        draw_text(surf,self.pseudo+cur,32,SCREEN_W//2,by+bh//2,C_BP)
        draw_text(surf,"ENTREE pour valider",17,SCREEN_W//2,535,GRY)


# -- Scoreboard affiché ---------------------------------------------
def draw_scoreboard_screen(surf,sb,t):
    surf.fill(BLK)
    glow(surf,C_BP,(SCREEN_W//2,68),180,40)
    draw_text(surf,">> HALL OF FAME <<",38,SCREEN_W//2,65,C_BP)
    pygame.draw.line(surf,C_HUD,(30,100),(SCREEN_W-30,100),1)
    cols=[("RANG",45),("PSEUDO",155),("SCORE",320),("KILLS",430),
          ("LVL",505),("MODE",565),("DIFF",640),("DATE",695)]
    for label,x in cols: draw_text(surf,label,13,x,120,C_HUD,center=False)
    pygame.draw.line(surf,GRY,(30,138),(SCREEN_W-30,138),1)
    row_c=[C_BP,WHT,C_POW]
    for i,e in enumerate(sb.top10()):
        y=152+i*62; c=row_c[min(i,2)] if i<3 else GRY
        if i%2==0: pygame.draw.rect(surf,(16,20,42),(30,y-13,SCREEN_W-60,32),border_radius=3)
        draw_text(surf,f"#{i+1}",16,45,y,c,center=False)
        draw_text(surf,str(e.get("pseudo","?")),18,155,y,c,center=False)
        draw_text(surf,f"{e.get('score',0):,}",18,320,y,C_BP if i==0 else c,center=False)
        draw_text(surf,str(e.get("kills",0)),16,430,y,c,center=False)
        draw_text(surf,str(e.get("level",1)),16,505,y,c,center=False)
        draw_text(surf,str(e.get("mode","?")),13,565,y,c,center=False)
        draw_text(surf,str(e.get("diff","?")),13,640,y,GRY,center=False)
        draw_text(surf,str(e.get("date","")),12,695,y,GRY,center=False)
    if not sb.top10(): draw_text(surf,"Aucun score",26,SCREEN_W//2,300,GRY)
    draw_text(surf,"ECHAP / ENTREE pour revenir",16,SCREEN_W//2,SCREEN_H-24,GRY)


# -- Credits --------------------------------------------------------
def draw_credits(surf,t):
    surf.fill(BLK)
    lines=[
        ("AIRCRAFT WAR 2D - EDITION DELUXE",36,C_BP,100),
        ("Projet Python - Cahier des charges + TOUS LES BONUS",18,GRY,150),
        ("-- FONCTIONNALITES --",22,C_HUD,210),
        ("Solo / Co-op local 2 joueurs / Multijoueur reseau TCP",16,WHT,248),
        ("Pseudo-3D parallax background (grille perspective)",16,WHT,276),
        ("IA avancee : formations V, pincer, spiral, swarm",16,WHT,304),
        ("Tir predictif, kamikaze, escorte boss",16,WHT,332),
        ("Boss multi-phases, drones, rage mode, bouclier",16,WHT,360),
        ("Sons procéduraux generes en temps reel (zero asset)",16,WHT,388),
        ("Effets ecran : shake, flash, glow, bloom, particules",16,WHT,416),
        ("Scoreboard avance : dates, mode, difficulte Top 10",16,WHT,444),
        ("5 types de power-ups, 3 niveaux d'armement",16,WHT,472),
        ("-- CONTROLES --",22,C_HUD,520),
        ("P1 : WASD + ESPACE (tir) + Q (bombe)",17,C_P1,558),
        ("P2 : Fleches + RSHIFT (tir) + RCTRL (bombe)",17,C_P2,588),
        ("ECHAP pour revenir",18,GRY,640),
    ]
    for text,sz,col,y in lines: draw_text(surf,text,sz,SCREEN_W//2,y,col)


# ===================================================================
# 19 - SCENE DE JEU
# ===================================================================
class GameScene:
    BOSS_EVERY = 5
    KILLS_BASE = 12
    SPAWN_RATE = 58

    def __init__(self, mode="solo"):
        self.mode=mode
        n_players=2 if mode in("coop","host","client") else 1
        self.players=[Player(pid=i) for i in range(n_players)]
        self.p_bul: List[Bullet]      = []
        self.e_bul: List[Bullet]      = []
        self.enemies: List[EnemyBase] = []
        self.powerups: List[PowerUp]  = []
        self.particles: List[Particle]= []
        self.boss: Optional[Boss]     = None
        self.score=0; self.kills=0; self.level=1
        self.wave_kills=0; self.frame=0; self.spawn_t=0
        self.boss_active=False; self.game_over=False
        self.bg=PseudoBG(); self.bombfx=BombFX(); self.fm=FormationMgr()
        self._net_tick=0; self._remote:dict={}
        self._wave_msg=""; self._wave_msg_t=0
        self._next_wave()

    def _alive_p(self): return [p for p in self.players if p.alive]

    def _next_wave(self):
        if self.game_over: return
        self._wave_msg=f"VAGUE {self.level} !"; self._wave_msg_t=140
        if self.level%self.BOSS_EVERY==0:
            self.boss_active=True
            self.boss=Boss(self.level//self.BOSS_EVERY)
            self.enemies.clear(); SFX.play("boss_warn")
        else:
            self.enemies.extend(self.fm.gen(self.level,self._alive_p()))
            SFX.play("level_up")

    def _drop(self,x,y):
        if random.random()<0.18: self.powerups.append(PowerUp(x,y))

    # -- Update -----------------------------------------------------
    def update(self, events):
        if self.game_over: return
        keys=pygame.key.get_pressed()

        if self.mode=="client":
            self._client_update(keys,events); return

        # Inputs joueurs
        for i,p in enumerate(self.players):
            if not p.alive: continue
            if self.mode=="host" and i==1:
                ni=self._get_net_input()
                if ni:
                    p.update(ni)
                    if ni.get("shoot"): p.shoot(self.p_bul)
                    if ni.get("bomb") and p.bombs>0:
                        p.bombs-=1; self._bomb(p)
                else: p.update({"dx":0,"dy":0})
            else:
                p.update(keys)
                ctrl=Player.CONTROLS[i]
                if keys[ctrl["shoot"]]: p.shoot(self.p_bul)
                for ev in events:
                    if ev.type==pygame.KEYDOWN and ev.key==ctrl["bomb"] and p.bombs>0:
                        p.bombs-=1; self._bomb(p)

        for b in self.p_bul: b.update()
        for b in self.e_bul: b.update()
        self.p_bul=[b for b in self.p_bul if b.alive]
        self.e_bul=[b for b in self.e_bul if b.alive]

        # Boss
        if self.boss and self.boss.alive:
            self.boss.update(self._alive_p(),self.e_bul,self.particles)
            self._col_p_bul_boss()
            for p in self._alive_p():
                if self.boss.get_rect().colliderect(p.get_rect()):
                    p.take_damage(self.particles)
        elif self.boss and not self.boss.alive:
            self.score+=self.boss.POINTS; self.boss=None
            self.boss_active=False; self.level+=1; self.wave_kills=0
            self._next_wave()

        # Spawn ennemi
        self.spawn_t-=1
        if self.spawn_t<=0 and not self.boss_active:
            self._spawn_one(); self.spawn_t=max(18,self.SPAWN_RATE-self.level*2)

        for en in self.enemies: en.update(self._alive_p(),self.e_bul)
        self._col_p_bul_en()
        self._col_en_pl()
        self.enemies=[e for e in self.enemies if e.alive]

        for pw in self.powerups: pw.update()
        self._col_pw()
        self.powerups=[p for p in self.powerups if p.alive]
        self._col_e_bul_pl()

        for pt in self.particles: pt.update()
        self.particles=[p for p in self.particles if not p.dead]
        self.bombfx.update(); self.bg.update(1.0+self.level*0.04); FX.update()

        if self.frame%4==0: self.score+=1
        kills_needed=self.KILLS_BASE+self.level*4
        if self.wave_kills>=kills_needed and not self.boss_active:
            self.level+=1; self.wave_kills=0; self._next_wave()

        self._wave_msg_t=max(0,self._wave_msg_t-1); self.frame+=1
        if not self._alive_p(): self.game_over=True

        if self.mode=="host" and NET.connected:
            self._net_tick+=1
            if self._net_tick>=FPS//NET_TICK:
                self._net_tick=0; NET.send(self._serialize())

    # -- Client update ----------------------------------------------
    def _client_update(self,keys,events):
        p=self.players[1]; p.update(keys)
        ctrl=Player.CONTROLS[1]
        inp={"type":"input",
             "dx":int(keys[ctrl["right"]])-int(keys[ctrl["left"]]),
             "dy":int(keys[ctrl["down"]])-int(keys[ctrl["up"]]),
             "shoot":bool(keys[ctrl["shoot"]]),"bomb":False}
        for ev in events:
            if ev.type==pygame.KEYDOWN and ev.key==ctrl["bomb"] and p.bombs>0:
                inp["bomb"]=True
        NET.send(inp)
        for msg in NET.recv_all():
            if msg.get("type")=="state": self._remote=msg
        s=self._remote
        if s:
            self.score=s.get("score",self.score)
            self.kills=s.get("kills",self.kills)
            self.level=s.get("level",self.level)
            for pi,pd in enumerate(s.get("players",[])):
                if pi<len(self.players):
                    pp=self.players[pi]
                    pp.x,pp.y=pd["x"],pd["y"]; pp.hp=pd["hp"]
                    pp.power=pd["power"]; pp.shield_timer=pd["shield"]
            self.enemies=[]
            for ed in s.get("enemies",[]):
                e=EnemyBase(ed["x"],ed["y"],ed["hp"],0,C_E1,0)
                e.max_hp=ed.get("max_hp",1); self.enemies.append(e)
            self.e_bul=[]
            for bd in s.get("ebullets",[]):
                self.e_bul.append(Bullet(bd["x"],bd["y"],0,0,C_BE,owner='enemy'))
        self.bg.update(1.0+self.level*0.04); FX.update()
        if not NET.connected: self.game_over=True

    def _get_net_input(self):
        for m in reversed(NET.recv_all()):
            if m.get("type")=="input": return m
        return None

    def _serialize(self):
        return {"type":"state","score":self.score,"kills":self.kills,"level":self.level,
                "players":[{"x":p.x,"y":p.y,"hp":p.hp,"power":p.power,
                             "shield":p.shield_timer} for p in self.players],
                "enemies":[{"x":e.x,"y":e.y,"hp":e.hp,"max_hp":e.max_hp}
                            for e in self.enemies[:30]],
                "ebullets":[{"x":b.x,"y":b.y} for b in self.e_bul[:60]]}

    # -- Collisions -------------------------------------------------
    def _col_p_bul_en(self):
        for b in self.p_bul:
            if not b.alive: continue
            for en in self.enemies:
                if en.alive and b.get_rect().colliderect(en.get_rect()):
                    b.alive=False
                    if en.take_hit(b.dmg,self.particles):
                        self.score+=en.points; self.kills+=1
                        self.wave_kills+=1; self._drop(en.x,en.y)

    def _col_p_bul_boss(self):
        if not self.boss or not self.boss.alive: return
        for b in self.p_bul:
            if not b.alive: continue
            for d in self.boss.drones:
                if d.alive and b.get_rect().colliderect(d.get_rect()):
                    b.alive=False; d.take_hit(b.dmg,self.particles); break
            if not b.alive: continue
            if b.get_rect().colliderect(self.boss.get_rect()):
                b.alive=False
                if self.boss.take_hit(b.dmg,self.particles):
                    self.kills+=1

    def _col_en_pl(self):
        for en in self.enemies:
            if not en.alive: continue
            for p in self._alive_p():
                if en.get_rect().colliderect(p.get_rect()): p.take_damage(self.particles)

    def _col_e_bul_pl(self):
        for b in self.e_bul:
            if not b.alive: continue
            for p in self._alive_p():
                if b.get_rect().colliderect(p.get_rect()):
                    b.alive=False; p.take_damage(self.particles)

    def _col_pw(self):
        for pw in self.powerups:
            if not pw.alive: continue
            for p in self._alive_p():
                if pw.get_rect().colliderect(p.get_rect()):
                    pw.alive=False; self._apply_pw(pw,p)

    def _apply_pw(self,pw,p):
        explode(self.particles,pw.x,pw.y,pw.color,n=15); SFX.play("powerup")
        if pw.kind=="weapon":  p.power=min(3,p.power+1); self.score+=50
        elif pw.kind=="shield": p.shield_timer=330; self.score+=30; SFX.play("shield_up")
        elif pw.kind=="life":  p.hp=min(Player.MAX_HP,p.hp+1); self.score+=40
        elif pw.kind=="bomb":  p.bombs=min(5,p.bombs+1); self.score+=20
        elif pw.kind=="speed": self.score+=60

    # -- Spawn ------------------------------------------------------
    def _spawn_one(self):
        ap=self._alive_p()
        if not ap: return
        x=random.randint(40,SCREEN_W-40); px=ap[0].x; py=ap[0].y
        r=random.random(); dm=DIFF_MULT[CFG["difficulty"]]
        hp=max(1,int((1+self.level*0.35)*dm)); spd=1.5+self.level*0.1
        if   r<0.28: self.enemies.append(EnemyBase(x,-40,hp,spd,C_E1,12+self.level*2))
        elif r<0.50: self.enemies.append(ZigzagEnemy(x,-40,self.level))
        elif r<0.68: self.enemies.append(DiverEnemy(x,-40,px,py,self.level))
        elif r<0.82 and self.level>=3:
            self.enemies.append(PredictorEnemy(x,-40,self.level))
        else: self.enemies.append(KamikazeEnemy(x,-40,px,py,self.level))

    def _bomb(self,p):
        self.bombfx.trigger(); FX.flash((255,210,0),10); FX.shake(14,22)
        for en in self.enemies:
            if en.alive:
                en.alive=False; self.score+=en.points; self.kills+=1
                self.wave_kills+=1; explode(self.particles,en.x,en.y,en.color,n=20)
        self.e_bul.clear()

    # -- Draw -------------------------------------------------------
    def draw(self,surf):
        self.bg.draw(surf)
        for pw in self.powerups: pw.draw(surf)
        for b  in self.p_bul:   b.draw(surf)
        for b  in self.e_bul:   b.draw(surf)
        for en in self.enemies: en.draw(surf)
        if self.boss and self.boss.alive: self.boss.draw(surf)
        for p  in self.players: p.draw(surf)
        for pt in self.particles: pt.draw(surf)
        self.bombfx.draw(surf)
        if not self.game_over: FX.draw(surf)
        draw_hud(surf,self.players,self.score,self.level,
                 self.kills,self.boss_active,self.mode)
        if self._wave_msg_t>0:
            al=min(1.0,self._wave_msg_t/40)
            c=tuple(int(v*al) for v in C_BP)
            draw_text(surf,self._wave_msg,42,SCREEN_W//2,SCREEN_H//2,c)
            if self.boss_active:
                draw_text(surf,"!! BOSS INCOMMING !!",26,SCREEN_W//2,SCREEN_H//2+54,
                          tuple(int(v*al) for v in (255,80,0)))
        if self.mode in("host","client") and not NET.connected:
            draw_text(surf,"CONNEXION PERDUE",28,SCREEN_W//2,SCREEN_H//2+90,(255,80,80))


# ===================================================================
# 20 - GAME MANAGER (machine a etats)
# ===================================================================
class GameManager:
    def __init__(self):
        pygame.init()
        self.screen=pygame.display.set_mode((SCREEN_W,SCREEN_H))
        pygame.display.set_caption("AIRCRAFT WAR 2D - Edition Deluxe")
        self.clock=pygame.time.Clock()
        self.sb=Scoreboard(); self.state=S_MENU
        self.menu=MenuScreen(); self.opts=OptionsScreen()
        self.bg=PseudoBG(); self.t=0
        self.scene:  Optional[GameScene]   = None
        self.sinput: Optional[ScoreInput]  = None
        self.lobby:  Optional[LobbyScreen] = None

    def run(self):
        while True:
            events=pygame.event.get()
            for ev in events:
                if ev.type==pygame.QUIT: NET.close(); pygame.quit(); sys.exit()
                try:
                    self._handle(ev)
                except Exception as e:
                    print(f"[_handle] {e}")
            try:
                self._update(events)
            except Exception as e:
                print(f"[_update] {e}")
                # En cas de crash du jeu, revenir au menu proprement
                if self.state == S_PLAYING:
                    self.state = S_GAMEOVER
            # Shake uniquement pendant le jeu, jamais sur les menus/gameover
            if self.state == S_PLAYING:
                ox,oy = FX.offset
            else:
                ox,oy = 0,0
            render=pygame.Surface((SCREEN_W,SCREEN_H))
            try:
                self._draw(render)
            except Exception as e:
                print(f"[_draw] {e}")
                render.fill(BLK)
                draw_text(render,"ERREUR - ECHAP pour le menu",28,SCREEN_W//2,SCREEN_H//2,(255,80,80))
            self.screen.blit(render,(ox,oy))
            pygame.display.flip()
            self.clock.tick(FPS)

    def _handle(self,ev):
        if self.state==S_MENU:
            r=self.menu.handle(ev)
            if r=="SOLO":             self._start("solo")
            elif r=="CO-OP LOCAL":    self._start("coop")
            elif r=="HEBERGER":       self.lobby=LobbyScreen(True); self.state=S_LOBBY
            elif r=="REJOINDRE":      self.lobby=LobbyScreen(False); self.state=S_LOBBY
            elif r=="OPTIONS":        self.state=S_OPTIONS
            elif r=="SCORES":         self.state=S_SCOREBOARD
            elif r=="CREDITS":        self.state=S_CREDITS
            elif r=="QUITTER":        NET.close(); pygame.quit(); sys.exit()

        elif self.state==S_OPTIONS:
            r=self.opts.handle(ev)
            if r=="BACK": self.state=S_MENU

        elif self.state==S_LOBBY:
            r=self.lobby.handle(ev)
            if r=="BACK": NET.close(); self.state=S_MENU

        elif self.state==S_PLAYING:
            if ev.type==pygame.KEYDOWN and ev.key==pygame.K_ESCAPE:
                self.state=S_MENU

        elif self.state==S_GAMEOVER:
            if ev.type==pygame.KEYDOWN:
                if ev.key in (pygame.K_RETURN, pygame.K_SPACE) and self.scene:
                    self.sinput=ScoreInput(self.scene.score,self.scene.kills,
                                           self.scene.level,self.scene.mode)
                    self.state=S_SCOREINPUT
                elif ev.key == pygame.K_r and self.scene:
                    self._start(self.scene.mode)
                elif ev.key == pygame.K_ESCAPE:
                    self.state = S_MENU

        elif self.state==S_SCOREINPUT:
            self.sinput.handle(ev)
            if self.sinput.done:
                self.sb.add(self.sinput.pseudo,self.sinput.score,
                            self.sinput.kills,self.sinput.level,self.sinput.mode)
                self.state=S_SCOREBOARD

        elif self.state in(S_SCOREBOARD,S_CREDITS):
            if ev.type==pygame.KEYDOWN and ev.key in(pygame.K_ESCAPE,pygame.K_RETURN):
                self.state=S_MENU
            if ev.type==pygame.MOUSEBUTTONDOWN: self.state=S_MENU

    def _update(self,events):
        self.t+=1
        if self.state==S_LOBBY:
            self.lobby.update()
            if self.lobby.ready():
                mode="host" if self.lobby.is_host else "client"
                time.sleep(0.3); self._start(mode)
        elif self.state==S_PLAYING:
            self.scene.update(events)
            if self.scene.game_over:
                self.state=S_GAMEOVER
                # Arrêter immédiatement tous les effets d'écran
                FX.shake_t   = 0
                FX.shake_int = 0.0
                FX.flash_t   = 0
                FX.flash_a   = 0

    def _draw(self,surf):
        if   self.state==S_MENU:       self.menu.draw(surf,self.bg)
        elif self.state==S_OPTIONS:    self.opts.draw(surf)
        elif self.state==S_LOBBY:      self.lobby.draw(surf)
        elif self.state==S_PLAYING:    self.scene.draw(surf)
        elif self.state==S_GAMEOVER:
            # Fond figé : redessiner la scène SANS effets d'écran
            if self.scene:
                try:
                    # Sauvegarder et neutraliser temporairement FX
                    _st, _si, _ft, _fa = FX.shake_t, FX.shake_int, FX.flash_t, FX.flash_a
                    FX.shake_t=0; FX.shake_int=0; FX.flash_t=0; FX.flash_a=0
                    self.scene.draw(surf)
                    FX.shake_t, FX.shake_int, FX.flash_t, FX.flash_a = _st,_si,_ft,_fa
                except Exception:
                    surf.fill(BLK)
            ov=pygame.Surface((SCREEN_W,SCREEN_H),pygame.SRCALPHA)
            ov.fill((0,0,0,165)); surf.blit(ov,(0,0))
            glow(surf,(255,50,50),(SCREEN_W//2,280),240,65)
            draw_text(surf,"GAME OVER",72,SCREEN_W//2,260,(255,60,60))
            sc = self.scene.score if self.scene else 0
            kl = self.scene.kills if self.scene else 0
            lv = self.scene.level if self.scene else 1
            draw_text(surf,f"Score : {sc:,}",38,SCREEN_W//2,360,C_BP)
            draw_text(surf,f"Kills : {kl}   Niveau : {lv}",22,SCREEN_W//2,413,C_POW)
            draw_text(surf,"ENTREE  pour enregistrer le score",20,SCREEN_W//2,462,GRY)
            draw_text(surf,"R       pour rejouer directement",20,SCREEN_W//2,492,GRY)
            draw_text(surf,"ECHAP   pour revenir au menu",20,SCREEN_W//2,522,GRY)
        elif self.state==S_SCOREINPUT: self.sinput.draw(surf)
        elif self.state==S_SCOREBOARD: draw_scoreboard_screen(surf,self.sb,self.t)
        elif self.state==S_CREDITS:    draw_credits(surf,self.t)

    def _start(self,mode):
        self.scene=GameScene(mode=mode); self.state=S_PLAYING


# ===================================================================
# 21 - POINT D'ENTREE
# ===================================================================
if __name__=="__main__":
    GameManager().run()
