/* Copyright (C) 2026 kogeler */
/* The simple X11 application of the test: one window, prints what it receives. */
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <stdio.h>
int main(void) {
    Display *d = XOpenDisplay(NULL);
    if (!d) { puts("no display"); return 1; }
    int s = DefaultScreen(d);
    Window w = XCreateSimpleWindow(d, RootWindow(d, s), 60, 60, 400, 300, 0, 0, 0x2060c0);
    XStoreName(d, w, "check-fixture");
    XSelectInput(d, w, ExposureMask | KeyPressMask | ButtonPressMask | StructureNotifyMask);
    Atom del = XInternAtom(d, "WM_DELETE_WINDOW", False);
    XSetWMProtocols(d, w, &del, 1);
    XMapWindow(d, w);
    GC gc = XCreateGC(d, w, 0, NULL);
    unsigned long colors[] = {0x2060c0, 0xc02020, 0x20a040, 0xe0c020};
    int n = 0;
    setvbuf(stdout, NULL, _IOLBF, 0);
    puts("started");
    for (XEvent e;;) {
        XNextEvent(d, &e);
        if (e.type == KeyPress) {
            char buf[16] = {0}; KeySym k;
            XLookupString(&e.xkey, buf, 15, &k, NULL);
            printf("key %s\n", XKeysymToString(k));
        } else if (e.type == ButtonPress) {
            printf("button %u at %d,%d\n", e.xbutton.button, e.xbutton.x, e.xbutton.y);
            n++;
        } else if (e.type == ClientMessage) return 0;
        else if (e.type != Expose) continue;
        XSetForeground(d, gc, colors[n % 4]);
        XFillRectangle(d, w, gc, 0, 0, 2000, 2000);
        XFlush(d);
    }
}
