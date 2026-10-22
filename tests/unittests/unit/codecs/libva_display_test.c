/* This file is part of Xpra.
 * Copyright (C) 2026 kogeler
 * Xpra is released under the terms of the GNU GPL v2, or, at your option, any
 * later version. See the file COPYING for details.
 * A VA driver which needs no GPU: `libva_display_test.py` links `va_decode.c` with it. */
#include <va/va.h>
#include <va/va_drm.h>

VADisplay vaGetDisplayDRM(int fd) {
    static int display;
    return fd >= 0 ? &display : NULL;
}

VAStatus vaInitialize(VADisplay display, int *major, int *minor) {
    *major = VA_MAJOR_VERSION;
    *minor = VA_MINOR_VERSION;
    return VA_STATUS_SUCCESS;
}

const char *vaQueryVendorString(VADisplay display) {
    return "test driver";
}

VAStatus vaTerminate(VADisplay display) {
    return VA_STATUS_SUCCESS;
}

VAStatus vaQueryConfigProfiles(VADisplay display, VAProfile *profiles, int *count) {
    profiles[0] = VAProfileH264High;
    *count = 1;
    return VA_STATUS_SUCCESS;
}

VAStatus vaQueryConfigEntrypoints(VADisplay display, VAProfile profile, VAEntrypoint *entrypoints, int *count) {
    entrypoints[0] = VAEntrypointVLD;
    *count = 1;
    return VA_STATUS_SUCCESS;
}

VAStatus vaGetConfigAttributes(VADisplay display, VAProfile profile, VAEntrypoint entrypoint,
                               VAConfigAttrib *attrs, int count) {
    attrs[0].value = VA_RT_FORMAT_YUV420;
    return VA_STATUS_SUCCESS;
}

VAStatus vaCreateConfig(VADisplay display, VAProfile profile, VAEntrypoint entrypoint,
                        VAConfigAttrib *attrs, int count, VAConfigID *config) {
    *config = 1;
    return VA_STATUS_SUCCESS;
}

VAStatus vaDestroyConfig(VADisplay display, VAConfigID config) {
    return VA_STATUS_SUCCESS;
}

VAStatus vaQuerySurfaceAttributes(VADisplay display, VAConfigID config, VASurfaceAttrib *attrs, unsigned int *count) {
    *count = 0;
    return VA_STATUS_SUCCESS;
}

VAStatus vaCreateSurfaces(VADisplay display, unsigned int format, unsigned int width, unsigned int height,
                          VASurfaceID *surfaces, unsigned int count, VASurfaceAttrib *attrs, unsigned int nattrs) {
    for (unsigned int i = 0; i < count; i++)
        surfaces[i] = i + 1;
    return VA_STATUS_SUCCESS;
}

VAStatus vaDestroySurfaces(VADisplay display, VASurfaceID *surfaces, int count) {
    return VA_STATUS_SUCCESS;
}

VAStatus vaCreateContext(VADisplay display, VAConfigID config, int width, int height, int flags,
                         VASurfaceID *surfaces, int count, VAContextID *context) {
    *context = 1;
    return VA_STATUS_SUCCESS;
}

VAStatus vaDestroyContext(VADisplay display, VAContextID context) {
    return VA_STATUS_SUCCESS;
}
