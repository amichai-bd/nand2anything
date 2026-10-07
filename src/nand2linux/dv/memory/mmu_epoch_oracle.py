"""Architectural epoch oracle; no RTL state names or hierarchy observations."""
VA = 0xc0005000
ROOT_TABLE = 0x80004000
LEAF_TABLE = 0x80006000
FRESH_PA = 0x80009000
OLD_PA = 0x80005000
POINTER = (LEAF_TABLE >> 12) << 10 | 1
FRESH_LEAF = (FRESH_PA >> 12) << 10 | 0xcf  # supervisor RWX, V/A/D
OLD_LEAF = (OLD_PA >> 12) << 10 | 0xcf
OLD_SUPERPAGE = (0x80000000 >> 12) << 10 | 0xcf
ROOT_ADDRESS = ROOT_TABLE + ((VA >> 22) & 1023) * 4
LEAF_ADDRESS = LEAF_TABLE + ((VA >> 12) & 1023) * 4
FIELDS = ('request_valid', 'request_address', 'busy', 'result_valid',
          'page_fault', 'access_fault', 'fetch_ready', 'fetch_page_fault',
          'fetch_access_fault', 'data_address', 'fetch_address')
# `flush_fill` invalidates in the decode cycle of the stale PTE, the cycle
# its fill (or fault record) would land (MAS.md "TLB invalidation")
CASES = tuple((fetch, level, cancel, stale)
              for fetch in (False, True)
              for level in (1, 0)
              for cancel in (('retry', 'flush', 'flush_fill', 'rst', 'redirect') if fetch
                             else ('retry', 'flush', 'flush_fill', 'rst'))
              for stale in ((POINTER, OLD_SUPERPAGE) if level else (OLD_LEAF, 0)))


def no_epoch_result(sample):
    for field in ('result_valid', 'page_fault', 'access_fault', 'fetch_ready',
                  'fetch_page_fault', 'fetch_access_fault'):
        assert sample[field] == 0, (field, sample)


def request(sample, address):
    assert sample['request_valid'] == 1 and sample['request_address'] == address, sample


def cancelled(sample):
    no_epoch_result(sample)
    assert sample['busy'] == 0 and sample['request_valid'] == 0, sample


def fresh_result(sample, fetch):
    assert not any(sample[f] for f in ('page_fault', 'access_fault', 'fetch_page_fault', 'fetch_access_fault'))
    assert sample['fetch_ready' if fetch else 'result_valid'] == 1, sample
    assert sample['fetch_address' if fetch else 'data_address'] == FRESH_PA, sample
    assert sample['request_valid'] == 0, sample
