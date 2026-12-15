# Gel Analyzer 1.0.7 for macOS

This update improves automatic lane placement after you draw the well
guide and enter the number of wells. Include empty wells in the count.

## Download and update

[Download Gel Analyzer 1.0.7 for Mac](https://github.com/BRPollak/gel-analyzer/releases/download/v1.0.7/Gel-Analyzer-1.0.7-macOS-arm64.dmg)
for Apple Silicon (M1 or later) running macOS 14 or later. Export any work
in progress and quit Gel Analyzer. Open the disk image, drag **Gel Analyzer**
to **Applications**, then choose **Replace**. Eject the disk image and open
the app from Applications.

The app uses an ad hoc signature and has no Apple notarization. See the
[Mac installation guide](https://github.com/BRPollak/gel-analyzer#install-on-mac)
for first-launch instructions. Windows users can continue to download
[version 1.0.6](https://github.com/BRPollak/gel-analyzer/releases/tag/v1.0.6).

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

Regression tests cover both well orientations, light and dark bands, guide
shifts, merged outlines, partial selections, empty positions, and ladder
placement. An optional local test compares seven lanes against manually
adjusted borders. The test images are kept out of the repository.

See the [1.0.7 release page](https://github.com/BRPollak/gel-analyzer/releases/tag/v1.0.7)
for Mac build checks and SHA-256 checksums.
