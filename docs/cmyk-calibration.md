# Reproduce the Windows CMYK calibration

[日本語](cmyk-calibration_ja.md)

From the source directory, run Windows Python 3.10 or later with the standard library. Choose a new output filename.

```powershell
python -I -S -B tools/calibrate_cmyk_windows.py --out measured-cmyk.bin
Get-FileHash -LiteralPath measured-cmyk.bin -Algorithm SHA256
```

The expected file is 393,216 bytes with SHA-256 `accff6eeb6718a3f898fb86ca84617203df514a86a9fc739c3243b6a302b27bb`. The tool enumerates installed CMYK profiles and uses the registered standard sRGB profile. If Windows lists more than one CMYK profile, pass its filename with `--cmyk-profile`. The tool writes the file once the measurements reproduce the expected digest.

The tool measures the response of the public Windows color translation API at 65,536 combinations of cyan, magenta, yellow and black. Synthetic ramps locate the grid and establish the precision of the measurements. Further samples between neighboring grid points resolve ambiguous 16-bit readings. For the 658 red components that could represent either zero or one, the tool verifies both bounds produce exactly the same 8-bit result at every affected input. It then compares 131,072 validation colors with Windows. [Color translation API](https://learn.microsoft.com/windows/win32/api/icm/nf-icm-translatecolors) · [Bitmap translation API](https://learn.microsoft.com/windows/win32/api/icm/nf-icm-translatebitmapbits)

The output contains 16 × 16 × 16 × 16 measured RGB triples in big-endian unsigned 16-bit format, with K varying fastest. The portable JPEG decoder uses these values for RGB8 display. The calibration describes the reference Windows transform used for the Emuera comparison. The source ZIP contains the independent measurement tool and the bundled response.
