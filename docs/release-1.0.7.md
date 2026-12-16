# Gel Analyzer 1.0.7 for Windows and macOS

This update improves automatic lane placement after you draw the well
guide and enter the number of wells. Include empty wells in the count.

## Download and update

Export any work in progress and close Gel Analyzer before updating.

### Windows

[Download Gel Analyzer 1.0.7 for Windows](https://github.com/BRPollak/gel-analyzer/releases/download/v1.0.7/Gel-Analyzer-1.0.7-Windows-x64-Setup.exe)
for Windows 10 version 22H2 or Windows 11 on 64-bit Intel or AMD PCs with
.NET Framework 4.8 or later. Run the installer to update your existing copy.
It includes Python and the offline Microsoft WebView2 Runtime installer.
The app and installer are unsigned, so Windows may show an unknown-publisher
warning. See the [Windows installation guide](https://github.com/BRPollak/gel-analyzer#install-on-windows).

### Mac

[Download Gel Analyzer 1.0.7 for Mac](https://github.com/BRPollak/gel-analyzer/releases/download/v1.0.7/Gel-Analyzer-1.0.7-macOS-arm64.dmg)
for Apple Silicon (M1 or later) running macOS 14 or later. Open the disk
image, drag **Gel Analyzer** to **Applications**, then choose **Replace**.
Eject the disk image and open the app from Applications.

The app uses an ad hoc signature and has no Apple notarization. See the
[Mac installation guide](https://github.com/BRPollak/gel-analyzer#install-on-mac)
for first-launch instructions.

## Lane placement

Gel Analyzer checks for evenly spaced bands independently of the initial well
outlines. When enough bands agree, it uses their spacing to refine the centers
and widths of lanes with faint or broken outlines. Several bands in one ladder
contribute one position to the fit. A merged outline can give way to two
separate lanes, and a single empty position can follow its neighbors' spacing.

Labels use the center of each lane. Check the first and last lanes, any
positions marked as inferred, and any closely spaced samples. Curved bands can
extend slightly beyond a centered box. Choose **Adjust** to change the borders
before confirming the lanes.

## Validation

Both installers use [commit `73855da`](https://github.com/BRPollak/gel-analyzer/commit/73855dac5ff95ddb67686907f6d59de8ec91efd6)
and the same dependency lockfile.

Regression tests cover both well orientations, light and dark bands, guide
shifts, merged outlines, partial selections, empty positions, and ladder
placement. An optional local test compares seven lanes against manually
adjusted borders. The test images are kept out of the repository.

In the [Windows build](https://github.com/BRPollak/gel-analyzer/actions/runs/49665912068),
the Windows Server 2022 and 2025 runners each passed 1,480 Python tests
(21 skipped) and all 184 JavaScript tests. The 2022 runner also passed a
simulated upgrade using the current app packaged with an earlier version number.

On the 2025 runner, the original test checked for a WebView2 page too early.
After the test was updated to wait for the page, the [same installer passed
on both runners](https://github.com/BRPollak/gel-analyzer/actions/runs/49746555191).
Checks covered installation, reinstallation, native file dialogs, annotation,
PNG, JPEG, TIFF and SVG exports, shutdown, and uninstall. Manual testing on
Windows 10 or 11, offline setup without WebView2, and SmartScreen behavior
after download remain unverified.

The [Windows installer](https://github.com/BRPollak/gel-analyzer/releases/download/v1.0.7/Gel-Analyzer-1.0.7-Windows-x64-Setup.exe)
has SHA-256 `e53ebc339ac08df9c2f1dd641bbe3498919761769a03c4280fb0c33d0f096932`.

See the [1.0.7 release page](https://github.com/BRPollak/gel-analyzer/releases/tag/v1.0.7)
for both platforms' validation archives and SHA-256 checksums.
