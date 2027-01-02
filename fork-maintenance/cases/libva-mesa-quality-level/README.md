# Do not use the VA quality level of radeonsi as a speed scale

Code: the `Fork-Case: libva-mesa-quality-level` commit on `develop`
(`make -C fork-maintenance case-show CASE=libva-mesa-quality-level`).

Second review passed: 2027-01-02, on the upstream base `fca5591657`.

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

Reproduced with `va_encode.c` of plain upstream on Raphael (VCN 3.1, Mesa 26.2), quality 100, speed 98, a scrolling page of 3790x2084, the median of 100 frames,
the same in three runs:

| | encode | of it `vaSyncSurface()` | size of a frame |
| --- | --- | --- | --- |
| level 31 | 34 ms | 32 ms | 82 KB |
| no level | 14 ms | 12 ms | 77 KB |

The ratio is the same for smaller windows, where it is hardly visible: 9.5 ms against 4.0 for 1920x1080.

An APU has one video engine for both directions. When the client runs on the same machine and decodes with libva as well, its decoder waits for the encoder: a frame took
the decoder 10 ms alone, 35 ms beside the encoder with level 31, and 14 ms beside the encoder without a level.

A server and a client with the complete stack of the fork on the same Raphael host, a window of 3790x2084 whose whole picture changes, updates per second:

| Options of the client | without the case | with it |
| --- | --- | --- |
| `--quality=100 --speed=98` | 21.8, 21.7 | 35.1, 35.2 |
| `--min-quality=90 --min-speed=90` | 23.1, 28.1, 31.8, 34.5, 34.7 | 34.5, 35.0 |
| default | 34.1, 34.3, 34.3 | 34.8, 35.2 |

Who meets it: a server with an AMD GPU and the libva encoder, while the speed is in one of the slow bands. The automatic speed of the default options passes through
them as well. On plain upstream, with a window of 3790x2084 whose whole picture changes, 144 of 357 frames of three sessions were encoded at a slow level:
31 to 33 ms, against 17 to 18 ms for the other frames of the same sessions. The user does not always see it. In these sessions the client decoded in software, 77 ms and more for a frame, and
was the limit; in those of the table, with the default options, the speed reached 99 within half a second.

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

Level 1 would be wrong: its bits say "speed preset", but Mesa treats this number as "default", with the balanced preset, pre-encoding and VBAQ.

`has_speed_scale()` recognizes `radeonsi`, the driver of every AMD GPU, by its name in the vendor string. All other drivers, also unknown ones, keep the scale
which VA-API defines:

- `iHD` of Intel takes the number as its "target usage", 1 to 7, and `i965` has 1 to 2 or 1 to 7, the highest being the fastest;
- the D3D12 driver of Mesa passes the number on to D3D12 as a level;
- the other drivers of Mesa have no quality levels.

This was read in their sources, and not measured: there was no such GPU.

Mesa has the name in the string since 23.3.0. The versions 22.3 to 23.2 have the bits but not the name. They are left out: the distributions with such a Mesa
have a libva older than the 2.18 which `setup.py` requires, so the codec is not built there.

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
encoder for the speed 98, also after the speed was changed and changed back, for two vendor strings. Intel keeps 31, and
radeonsi must give 0. Without the case the assertion of the level fails. The module is skipped without a C
compiler or the headers of libva.

The driver of the test does not encode. That no level means the fastest preset is a property of Mesa, measured as above.

## Durable live or package boundary

The two hardware profiles and `live-h264` encode with VA-API on an AMD GPU, and check the stream, the decoder and the pixels. They do not check the time or the rate: these
depend on the machine, and other profiles use the same GPU at the same time.

## Invariants not to simplify

- Do not send level 1 as "the fastest preset".
- Do not include all drivers of Mesa: for D3D12 the number is a scale.

## Required validation

[Canonical validation](../../docs/runbooks/validation.md): `case-check` and `stack-check`, the focused modules of the
manifest in the modes `tests-only` and `patched`, the three full legs, and the complete live suite. The hardware profiles need an AMD GPU.
