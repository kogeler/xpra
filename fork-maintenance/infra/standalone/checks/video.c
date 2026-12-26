/* Copyright (C) 2026 kogeler */
/* 640x480 at 30 fps: four flat quarters of known colours with a bar moving over them */
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <unistd.h>
int main(void) {
    Display *d = XOpenDisplay(NULL); if (!d) return 1;
    int s = DefaultScreen(d), W = 640, H = 480;
    Window w = XCreateSimpleWindow(d, RootWindow(d, s), 0, 0, W, H, 0, 0, 0);
    XStoreName(d, w, "check-video"); XMapWindow(d, w);
    Pixmap p = XCreatePixmap(d, w, W, H, DefaultDepth(d, s)); GC gc = XCreateGC(d, w, 0, NULL);
    unsigned long c[] = {0xc02020, 0x20a040, 0x2060c0, 0xe0c020};
    for (int n = 0;; n = (n + 8) % W) {
        for (int i = 0; i < 4; i++) { XSetForeground(d, gc, c[i]); XFillRectangle(d, p, gc, i % 2 * W / 2, i / 2 * H / 2, W / 2, H / 2); }
        XSetForeground(d, gc, 0xffffff); XFillRectangle(d, p, gc, n, 200, 40, 80);
        XCopyArea(d, p, w, gc, 0, 0, W, H, 0, 0); XSync(d, False); usleep(33000);
    }
}
