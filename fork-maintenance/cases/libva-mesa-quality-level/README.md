# Do not use the VA quality level of Mesa as a speed scale

Code: the `Fork-Case: libva-mesa-quality-level` commit on `develop`
(`make -C fork-maintenance case-show CASE=libva-mesa-quality-level`).

## Boundary

VA-API describes the quality level as a scale from 1, the best quality, to the highest level, the fastest. `speed_to_quality_level()` maps
the speed of Xpra to it. The VA frontend of Mesa advertises 32 levels for `radeonsi`, but reads the number as bits
(`vlVaQualityBits` in `va_private.h`):

| Bits | Meaning |
| --- | --- |
| 0 | valid setting |
| 1 and 2 | preset: speed, balance, quality, high quality |
| 3 | pre-encoding |
| 4 | VBAQ |

The speeds 86 to 98 become the levels 28 to 31: the slowest presets with pre-encoding. The bands 9 to 20, 34 to 46 and 60 to 72 select slow presets
as well. The speeds 99 and 100 become 32, where all these bits are zero: the fastest preset, by accident.

## What breaks without the case

H.264 of a large window is slow on AMD graphics. It was caught in real use, by scrolling a maximized Spotify window (3790x2084, Renoir) with
VA-API: 9 to 12 frames per second, while a small window of the same session had 50. `xpra info` showed quality 100, speed 98, the quality level 31 of 32
and about 70 ms for a frame.

Reproduced with `va_encode.c` itself on Raphael (VCN 3.1), quality 100, speed 98, a scrolling page of 3790x2084:

| | encode | size of a frame |
| --- | --- | --- |
| level 31 | 40 to 42 ms | 153 KB |
| no level | 15 to 16 ms | 144 KB |

Of these, 2 ms are the upload, and the rest is `vaSyncSurface()`: the hardware needs 13 ms for a frame of this size also with its fastest preset.

An APU has one video engine for both directions. When the client runs on the same machine, its decoder waits for the encoder: a frame took
the decoder 10 ms alone, 35 ms beside the encoder with level 31, and 14 ms beside the encoder without a level.

A server and a client on the same Raphael host, a window of 3790x2084 whose whole picture changes, updates per second:

| Options of the client | without the case | with it |
| --- | --- | --- |
| `--quality=100 --speed=98` | 21.8, 21.7 | 35.1, 35.2 |
| `--min-quality=90 --min-speed=90` | 23.1, 28.1, 31.8, 34.5, 34.7 | 34.5, 35.0 |
| default | 34.1, 34.3, 34.3 | 34.8, 35.2 |

Who meets it: a server with an AMD GPU and the libva encoder, while the speed is in one of the slow bands. With the default options the speed reached 99
within half a second under this load, and nothing was visible; a frame took 15 ms instead of 13, because Mesa decides about pre-encoding at the first
frame, which had the speed 80. A lighter load, which leaves the speed lower, was not measured.

## Embedded-source context

`512776d565` added the mapping, "where higher levels favour speed". This is right for the drivers of Intel. The file is the same in the current
upstream `master`. Mesa has the bits since version 22.3 and says in `config.c` that the range "isn't strictly faster when higher value used".

`va_decode.c` recognizes a driver by the beginning of its vendor string as well.

## Surrounding code and ownership map

`libva_encoder_create()` asks for `VAConfigAttribEncQualityRange` and keeps `quality_levels` and `quality_level`.
`libva_encoder_set_speed()` computes the level again. `create_quality_level_buffer()` sends it with each picture, and sends nothing when it is 0.
`xpra info` shows both.

## Mechanism and lifecycle

A driver without a speed scale now takes the path which exists for a driver without quality levels: one level, level 0, nothing sent. Mesa then uses
its initial state, which is the speed preset without pre-encoding and VBAQ. A change of the speed keeps level 0.

Level 1 would be wrong: its bits say "speed preset", but Mesa treats this number as "default", with the balanced preset and VBAQ.

`has_speed_scale()` recognizes the frontend, because the frontend decodes the bits:

| Vendor string | Scale |
| --- | --- |
| `Mesa Gallium driver ... for D3D12 (...)` | yes: this driver passes the number on to D3D12 as a level |
| any other `Mesa Gallium driver ...` | no. The name `radeonsi` is there only since Mesa 24 |
| all others, also unknown ones | yes, as VA-API defines it |

The bits are decoded in the common frontend, so this holds for every AMD GPU, not for one model. The drivers of Intel have a real scale: `iHD` takes the
number as its "target usage", 1 to 7, and `i965` has 1 to 2 or 1 to 7, the highest being the fastest. This was read in their sources, and not measured:
there was no Intel GPU. The `virgl` driver of Mesa has no quality levels.

## Case-commit and integration ownership

`va_encode.c`, a C program in `tests/xpra/codecs/`, and the method of `libva_parser_test.py` which runs it. No dependency.

## Commit scope and non-goals

The other presets are not offered for low speeds. Measured with a constant QP at five qualities, against no level: the preset `quality` with pre-encoding
gives the same or up to 0.2 dB less on a scrolling page with up to 1.5% more data, and 0.1 to 0.3 dB more on video with up to 4% less data, for
two to three times the time. The balanced preset lies between them.

The upload through a mapped surface stays: it takes 2 ms.

## Regression design and clean control

`test_encoder_quality_level` in `unit.codecs.libva_parser_test` builds and runs `tests/xpra/codecs/test_libva_quality_level.c`, like the other C programs of
that module. It includes `va_encode.c` and replaces the functions of libva by a driver which needs no GPU and offers 32 levels. It reads the level of the
encoder for the speeds 0, 98 and 100, also after the speed was changed and changed back, for four vendor strings. Intel and D3D12 keep 1, 31
and 32; both forms of the string of radeonsi must give 0. Without the case the assertion of the level fails. The module is skipped without a C
compiler or the headers of libva.

The driver of the test does not encode. That no level means the fastest preset is a property of Mesa, measured as above.

## Durable live or package boundary

The two hardware profiles and `live-h264` encode with VA-API on an AMD GPU, and check the stream, the decoder and the pixels. They do not check the time or the rate: these
depend on the machine, and other profiles use the same GPU at the same time.

## Invariants not to simplify

- Do not send level 1 as "the fastest preset".
- Do not recognize only `radeonsi`: older versions do not say it.
- Do not include D3D12: there the number is a scale.

## Required validation

[Canonical validation](../../docs/runbooks/validation.md): `case-check` and `stack-check`, the focused modules of the
manifest in the modes `tests-only` and `patched`, the three full legs, and the complete live suite. The hardware profiles need an AMD GPU.
