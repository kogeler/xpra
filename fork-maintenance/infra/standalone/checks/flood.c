/* Copyright (C) 2026 kogeler */
/* repaints a large window with noise, 30 times per second, to produce far more data than the link carries;
 * SIGUSR1 ends it: the window gets one colour and stays like that.
 * With an argument, every SIGUSR1 paints the noise once and, a moment later, the next colour. */
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <signal.h>
#include <stddef.h>
#include <stdlib.h>
#include <unistd.h>
static volatile sig_atomic_t finished;
static void finish(int number) { (void)number; finished = 1; }
int main(int argc, char **argv) {
    (void)argv;
    Display *d = XOpenDisplay(NULL); if (!d) return 1;
    int s = DefaultScreen(d), W = 1100, H = 700;
    Window w = XCreateSimpleWindow(d, RootWindow(d, s), 0, 0, W, H, 0, 0, 0);
    XStoreName(d, w, "check-fixture"); XSelectInput(d, w, ExposureMask); XMapWindow(d, w);
    GC gc = XCreateGC(d, w, 0, NULL);
    unsigned *p = malloc(W * H * 4 + 65536 * 4);
    for (int i = 0; i < W * H + 65536; i++) p[i] = random();
    XImage *im = XCreateImage(d, DefaultVisual(d, s), DefaultDepth(d, s), ZPixmap, 0, (char *)p, W, H, 32, W * 4);
    if (argc > 1) {
        unsigned long colours[] = {0x20a040, 0xc02020};
        sigset_t set; int number;
        sigemptyset(&set); sigaddset(&set, SIGUSR1); sigprocmask(SIG_BLOCK, &set, NULL); XSync(d, False);
        for (int n = 0;; n++) {
            sigwait(&set, &number);
            XPutImage(d, w, gc, im, 0, 0, 0, 0, W, H); XSync(d, False); usleep(60000);
            XSetForeground(d, gc, colours[n % 2]); XFillRectangle(d, w, gc, 0, 0, W, H); XSync(d, False);
        }
    }
    signal(SIGUSR1, finish);
    while (!finished) { im->data = (char *)(p + random() % 65536); XPutImage(d, w, gc, im, 0, 0, 0, 0, W, H); XSync(d, False); usleep(33000); }
    XSetForeground(d, gc, 0x20a040);
    for (XEvent e;; XNextEvent(d, &e)) { XFillRectangle(d, w, gc, 0, 0, W, H); XFlush(d); }
}
