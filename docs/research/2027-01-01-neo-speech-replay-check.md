# Check a timing pattern against paired recordings

The first analysis of 1,581 recorded prompts found 46.94%, 24.37%, 21.41% and 52.17% missing endings as the interval to the next block boundary increased. Combining the outside two groups is a follow-up motivated by those numbers. This grouping was not selected in advance.

Use the same 60 ms bins on the existing streaming replay of 12 other recordings. We already know six changed outcome and there were 18 missed ends among the 48 placements. The grouping by distance from the *end* of a recording to a block boundary has not yet been examined. Obtain lengths from the original PCM files and verify each against the original SHA-256. Add the actual starting silence of 500, 560, 620 or 680 ms. Require exactly one placement per bin for each unique audio digest. Within each recording compare missed ends in the two outer bins with the two inner bins. Report totals and how many individual recordings go in each direction, including ties. Treat this as a small consistency check. It cannot determine the effects of changing speakers or using a real microphone.

For the original 1,581 examples show the combined outer and inner groups by application and duration. Report the range from omitting a single application. This is diagnostic work on saved outputs only.
