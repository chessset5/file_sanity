# Project Wide

[ ] Make a new ETA calculator
* Based on each file's size, smaller files require higher ETA times due to 
    more overhead, while larger files more or less have perfectly calculatable
    ETA.
* Maybe add an overhead to all remaining files? 0.1 ms or something?
    And use a standard read speed for all files? like 100 MB/s * Size + 0.1 ms? ... 

# Sub process specific
TODOs for speific sub projects

## Checker.py
[ ] make the checks threaded for files under a certain size.
*  maybe <1 MB, have them all be read in a threaded manner to max out the disk IO.



