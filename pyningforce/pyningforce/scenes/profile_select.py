# pyningforce/scenes/profile_select.py
import pygame
from typing import Optional
from ..engine.saveio import list_profiles, sanitize_profile_name, profile_exists

class ProfileSelectScene:
    def __init__(self, win_size=(1024, 768)):
        self.window = pygame.display.set_mode(win_size, pygame.RESIZABLE)
        pygame.display.set_caption("PyningForce - Select Profile")
        self.clock = pygame.time.Clock()
        self.font = pygame.font.SysFont(None, 48)
        self.font_small = pygame.font.SysFont(None, 28)

        self.profiles = list_profiles()
        self.index = 0

        self.mode = "select"  # or "new"
        self.new_text = ""

    def run(self) -> str:
        while True:
            self.clock.tick(60)
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    raise SystemExit

                if event.type == pygame.VIDEORESIZE:
                    self.window = pygame.display.set_mode(event.size, pygame.RESIZABLE)

                if event.type == pygame.KEYDOWN:
                    if self.mode == "select":
                        if event.key == pygame.K_UP:
                            self.index = max(0, self.index - 1)
                        elif event.key == pygame.K_DOWN:
                            self.index = min(len(self._entries()) - 1, self.index + 1)
                        elif event.key == pygame.K_RETURN:
                            choice = self._entries()[self.index]
                            if choice == "__new__":
                                self.mode = "new"
                                self.new_text = ""
                            else:
                                return choice
                        elif event.key == pygame.K_ESCAPE:
                            # fallback: pick first or default
                            return self.profiles[0] if self.profiles else "default"

                    elif self.mode == "new":
                        if event.key == pygame.K_ESCAPE:
                            self.mode = "select"
                        elif event.key == pygame.K_BACKSPACE:
                            self.new_text = self.new_text[:-1]
                        elif event.key == pygame.K_RETURN:
                            name = sanitize_profile_name(self.new_text)
                            if not name:
                                continue
                            # avoid accidental overwrite: if exists, just select it
                            # (later you can prompt)
                            if profile_exists(name):
                                return name
                            # create by selecting it; first save will create the file
                            return name
                        else:
                            ch = event.unicode
                            if ch:
                                self.new_text += ch

            self.draw()

    def _entries(self):
        # show existing + New Profile option
        entries = list(self.profiles)
        entries.append("__new__")
        return entries

    def draw(self):
        self.window.fill((15, 18, 24))
        w, h = self.window.get_size()

        title = self.font.render("Select Profile", True, (240, 240, 255))
        self.window.blit(title, (40, 40))

        entries = self._entries()
        y = 140
        for i, p in enumerate(entries):
            label = "New Profile..." if p == "__new__" else p
            color = (255, 230, 120) if i == self.index else (220, 220, 235)
            txt = self.font_small.render(label, True, color)
            self.window.blit(txt, (60, y))
            y += 42

        if self.mode == "new":
            prompt = self.font_small.render("Type a name/initials, Enter to confirm, Esc to cancel:", True, (200, 200, 220))
            self.window.blit(prompt, (40, h - 140))
            box = self.font_small.render(self.new_text or "_", True, (255, 255, 255))
            self.window.blit(box, (40, h - 100))

        pygame.display.flip()
