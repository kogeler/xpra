# Avoid the wrong colours of libyuv 1904 on arm64

Code: the `Fork-Case: libyuv-i8mm-colours` commit on `develop`
(`make -C fork-maintenance case-show CASE=libyuv-i8mm-colours`).

## Boundary

The server converts the picture of a window to YUV before it encodes video. For the highest
quality it uses the format 4:4:4 and `ARGBToI444()` of libyuv. Version 1904 of the library, the
one of Debian 13, returns wrong colours there on arm64 processors which have the `i8mm`
instructions.

Affected are servers on Debian 13 for arm64 with such a processor, for example Neoverse V1 and
N2, with the default options. Not affected are processors without these instructions (Cortex-A53,
A72 and A76, Neoverse N1), other formats, amd64, and Ubuntu 26.04 with version 1922.

## What breaks without the case

Video of the highest quality has the wrong colours everywhere: the difference to the original is
4.9 dB instead of 47. The user sees it in every window which is encoded as 4:4:4 video.

It was caught by `unit.codecs.csc_colorspace_test`, when the standalone executable for Debian 13
was built and checked on an arm64 runner of GitHub for the first time. It happens each time.

## Embedded-source context

The defect belongs to libyuv, which has changed this code since (version 1906) and is right in
version 1922. Debian 13 keeps its version. The maintainer does not want workarounds for defects
which their owner has already fixed, and made one exception, `139ce16fe8`, for the versions which
have the defect only. The operator decided to keep this one in the fork; it is not offered.

The module already chooses by `LIBYUV_VERSION` at build time what it can use.

Rejected: not to offer 4:4:4 with this version. The slower converter of Xpra would replace it on all
processors. Rejected: to bundle a newer libyuv in the executable, which takes its codecs from the
distribution.

Known divergence: M10 of the [canon](../../docs/runbooks/case-review.md#the-canon-constraints-from-the-maintainer).
The scenario needs it, because no newer package exists for Debian 13. Retire the case with the support
for Debian 13, or when Debian updates the library.

## Surrounding code and ownership map

| Part | Owner |
| --- | --- |
| The conversion, and the choice of instructions | libyuv, `MaskCpuFlags()` in `libyuv/cpu_id.h` |
| Its use | `xpra/codecs/libyuv/converter.pyx` |
| The choice of the format | the video pipeline of the server, `xpra/codecs/video.py` |

## Mechanism and lifecycle

libyuv chooses the fastest code for the processor at run time. When the module is imported, it removes
`i8mm` from the list, once and for the whole process. libyuv then uses the code for older processors,
which is right. Nothing is compiled in for other versions or architectures, and the call is empty there.

A processor without these instructions keeps the same list.

## Case-commit and integration ownership

One helper beside the existing ones and one call. No dependency, and no other case touches the module.

## Commit scope and non-goals

Other conversions which would use `i8mm` become a little slower with this version. Whether they are
right was not examined; the tests of the module found no other wrong one.

## Regression design and clean control

`test_BGRX_to_YUV` in `unit.codecs.csc_colorspace_test`, which upstream owns, compares every conversion
with the expected colours, and `test_BGRX_to_YUV_snr` measures the difference after a round trip. The first one
fails without this case on an affected processor, and only there. The case owns no test: on this
computer it is an empty call, and the hosted arm64 build of Debian 13 is the control.

## Durable live or package boundary

The `unit` scenario of the standalone executable for Debian 13 on arm64, in every release.

## Invariants not to simplify

- Only the version which has the defect, and only on arm64.
- Call it before the first conversion: libyuv remembers its choice.

## Required validation

[Canonical validation](../../docs/runbooks/validation.md) with the manifest's module, the full legs, the
complete live suite, and the hosted build for Debian 13 on arm64.
