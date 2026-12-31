/*
 * The quality level which the libva encoder uses for a speed, with each kind of driver.
 * No VA display or GPU required: the functions of libva which the encoder calls are replaced here.
 * Used by tests/unittests/unit/codecs/libva_parser_test.py
 */

#undef NDEBUG
#include <assert.h>

#include "xpra/codecs/libva/va_encode.c"

/* most of these replacements do not need their arguments: */
#pragma GCC diagnostic ignored "-Wunused-parameter"

static const char *vendor;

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
    return vendor;
}

VAStatus vaTerminate(VADisplay display) {
    return VA_STATUS_SUCCESS;
}

VAStatus vaQueryConfigProfiles(VADisplay display, VAProfile *profiles, int *count) {
    profiles[0] = VAProfileH264Main;
    *count = 1;
    return VA_STATUS_SUCCESS;
}

VAStatus vaQueryConfigEntrypoints(VADisplay display, VAProfile profile, VAEntrypoint *entrypoints, int *count) {
    entrypoints[0] = VAEntrypointEncSlice;
    *count = 1;
    return VA_STATUS_SUCCESS;
}

VAStatus vaGetConfigAttributes(VADisplay display, VAProfile profile, VAEntrypoint entrypoint,
                               VAConfigAttrib *attrs, int count) {
    for (int i = 0; i < count; i++) {
        switch (attrs[i].type) {
        case VAConfigAttribRTFormat:
            attrs[i].value = VA_RT_FORMAT_YUV420;
            break;
        case VAConfigAttribRateControl:
            attrs[i].value = VA_RC_CQP;
            break;
        case VAConfigAttribEncPackedHeaders:
            attrs[i].value = VA_ENC_PACKED_HEADER_SEQUENCE | VA_ENC_PACKED_HEADER_SLICE;
            break;
        case VAConfigAttribEncQualityRange:
            attrs[i].value = 32;
            break;
        default:
            attrs[i].value = VA_ATTRIB_NOT_SUPPORTED;
        }
    }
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

static void check(const char *name, int slowest, int fast, int fastest) {
    const int speeds[] = {0, 98, 100}, levels[] = {slowest, fast, fastest};
    vendor = name;
    for (int i = 0; i < 3; i++) {
        LibVAEncoder *enc = NULL;
        assert(libva_encoder_create(&enc, "h264", "main", 0, 128, 128, 100, speeds[i], 1) == LIBVA_ENC_OK);
        assert(libva_encoder_get_quality_level(enc) == levels[i]);
        libva_encoder_set_speed(enc, 50);
        libva_encoder_set_speed(enc, speeds[i]);
        assert(libva_encoder_get_quality_level(enc) == levels[i]);
        libva_encoder_destroy(enc);
    }
    /* the driver is probed again for the next one: */
    libva_encode_shutdown();
}

int main(void) {
    setenv("XPRA_LIBVA_DEVICE", "/dev/null", 1);
    check("Intel iHD driver for Intel(R) Gen Graphics - 25.4.0 ()", 1, 31, 32);
    check("Mesa Gallium driver 26.1.6 for D3D12 (AMD Radeon Graphics)", 1, 31, 32);
    check("Mesa Gallium driver 26.1.6 for AMD Radeon Graphics (radeonsi, renoir, ACO, DRM 3.64, 7.3.11)", 0, 0, 0);
    /* before Mesa 24, without the name of the driver: */
    check("Mesa Gallium driver 23.1.0 for AMD Radeon Graphics (renoir, LLVM 15.0.7, DRM 3.54, 6.6.0)", 0, 0, 0);
    return 0;
}
