# Gel Analyzer 1.0.7

This source update improves automatic lane placement after you draw the well
guide and enter the number of wells. Include empty wells in the count.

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

The installer links in the README point to the published 1.0.6 downloads.
The 1.0.7 source changes do not update those installers.
