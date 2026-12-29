/* Copyright (C) 2026 kogeler */
/* repaints a large window with noise, 30 times per second, to produce far more data than the link carries;
 * SIGUSR1 ends it: the window gets one colour and stays like that.
 * With an argument the window starts blue, and every SIGUSR1 paints the noise once and, a moment later, the next colour.
 * The server hides the window until a client shows it, and X11 forgets what is painted meanwhile: each Expose repaints it. */
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <poll.h>
#include <signal.h>
#include <stddef.h>
#include <stdlib.h>
#include <sys/signalfd.h>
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
        unsigned long colours[] = {0x20a040, 0xc02020}, colour = 0x2040c0;
        sigset_t set; struct signalfd_siginfo info;
        sigemptyset(&set); sigaddset(&set, SIGUSR1); sigprocmask(SIG_BLOCK, &set, NULL); XSync(d, False);
        struct pollfd ready[] = {{ConnectionNumber(d), POLLIN, 0}, {signalfd(-1, &set, 0), POLLIN, 0}};
        for (int n = 0;;) {
            for (XEvent e; XPending(d);) {
                XNextEvent(d, &e);
                if (e.type == Expose && !e.xexpose.count) { XSetForeground(d, gc, colour); XFillRectangle(d, w, gc, 0, 0, W, H); }
            }
            XSync(d, False);
            if (XPending(d)) continue;
            if (poll(ready, 2, -1) < 0) return 1;
            if (!(ready[1].revents & POLLIN)) continue;
            if (read(ready[1].fd, &info, sizeof(info)) != sizeof(info)) return 1;
            XPutImage(d, w, gc, im, 0, 0, 0, 0, W, H); XSync(d, False); usleep(60000);
            colour = colours[n++ % 2];
            XSetForeground(d, gc, colour); XFillRectangle(d, w, gc, 0, 0, W, H); XSync(d, False);
        }
    }
    signal(SIGUSR1, finish);
    while (!finished) { im->data = (char *)(p + random() % 65536); XPutImage(d, w, gc, im, 0, 0, 0, 0, W, H); XSync(d, False); usleep(33000); }
    XSetForeground(d, gc, 0x20a040);
    for (XEvent e;; XNextEvent(d, &e)) { XFillRectangle(d, w, gc, 0, 0, W, H); XFlush(d); }
}
