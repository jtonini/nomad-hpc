"""1.68.1: zpool status read right: the last scrub's date and errors (the
date was cut from the wrong words: "21 with 0 errors on Fri Nov 27 ..."),
and the pool's own READ/WRITE/CKSUM, not any DEGRADED vdev's."""
from nomad.collectors.storage import ZFSPool, parse_zpool_status

STATUS = """  pool: tank
 state: ONLINE
  scan: scrub repaired 0B in 00:00:21 with 0 errors on Fri Nov 27 03:45:24 2026
config:

        NAME                                      STATE     READ WRITE CKSUM
        tank                                      ONLINE       0     0     0
          raidz2-0                                ONLINE       0     0     0
            sda                                   ONLINE       0     0     0

errors: No known data errors

  pool: data
 state: DEGRADED
status: One or more devices could not be used. Run 'zpool scrub' after replacing it.
  scan: scrub repaired 12K in 1 days 02:10:05 with 3 errors on Sun Nov 15 02:52:35 2026
config:

        NAME          STATE     READ WRITE CKSUM
        data          DEGRADED     0     0     0
          mirror-0    DEGRADED  1.2K     0     7
            sdb       ONLINE       0     0     0
            sdc       UNAVAIL      4     0     0

errors: No known data errors

  pool: busy
 state: ONLINE
  scan: scrub in progress since Mon Nov 30 01:00:00 2026
        1.20T / 4.00T scanned at 200M/s, 30% done
config:

        NAME        STATE     READ WRITE CKSUM
        busy        ONLINE       0     2     5
"""


def test_the_last_scrub_and_its_errors():
    pools = parse_zpool_status(STATUS, [ZFSPool("tank", "ONLINE"), ZFSPool("data", "DEGRADED"),
                                        ZFSPool("busy", "ONLINE")])
    tank, data, busy = pools
    assert tank.last_scrub == "Fri Nov 27 03:45:24 2026" and tank.scrub_errors == 0
    assert data.last_scrub == "Sun Nov 15 02:52:35 2026" and data.scrub_errors == 3
    assert busy.scrub_in_progress and busy.last_scrub is None


def test_the_pools_own_errors_not_a_vdevs():
    tank, data, busy = parse_zpool_status(STATUS, [ZFSPool("tank", "ONLINE"), ZFSPool("data", "DEGRADED"),
                                                   ZFSPool("busy", "ONLINE")])
    assert (tank.read_errors, tank.write_errors, tank.checksum_errors) == (0, 0, 0)
    assert (data.read_errors, data.write_errors, data.checksum_errors) == (0, 0, 0)   # mirror-0's 1.2K is not the pool's
    assert (busy.read_errors, busy.write_errors, busy.checksum_errors) == (0, 2, 5)


def test_older_words_and_shortened_counts():
    old = """  pool: tank
 scrub: scrub completed after 0h12m with 0 errors on Tue Oct  6 04:00:01 2026
config:
        NAME        STATE     READ WRITE CKSUM
        tank        DEGRADED  1.5K    2M     0
"""
    (tank,) = parse_zpool_status(old, [ZFSPool("tank", "DEGRADED")])
    assert tank.last_scrub == "Tue Oct  6 04:00:01 2026" and tank.scrub_errors == 0
    assert (tank.read_errors, tank.write_errors) == (1500, 2_000_000)
    # a pool zpool status doesn't name keeps what it had
    (other,) = parse_zpool_status(STATUS, [ZFSPool("elsewhere", "ONLINE")])
    assert other.last_scrub is None and other.read_errors == 0
