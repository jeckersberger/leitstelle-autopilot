"""
Which of several vehicle types fits best when a mission accepts all of them ("Löschfahrzeug" = LF 20, HLF 20, TSF-W ...).

Types of one family do the same job, so the nearest one goes. Extra kilometres hold back those that are worth more
elsewhere or bring less: an HLF only goes instead of an LF if it is clearly closer. For all other needs the order of
the ids decides (own type first, substitutes only when there is no other).
"""
HLF, SMALL_CREW, TANKER, HUGE_TANKER = 2, 3, 5, 15  # extra km
HELICOPTER = 15  # only when the doctor on the road would take much longer

FAMILIES = [
    {**dict.fromkeys((0, 1, 6, 7, 8, 9), 0), **dict.fromkeys((30, 90), HLF),  # LF, HLF (also counts as a rescue vehicle)
     **dict.fromkeys((37, 88, 89), SMALL_CREW),  # TSF-W, KLF, MLF: up to six people
     **dict.fromkeys((17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 87), TANKER), 121: HUGE_TANKER},  # their water is needed elsewhere
    {30: 0, 4: 0},  # HLF, RW
    {14: 0, 13: 0, 11: 0, 15: 0, 16: 0, 143: 5},  # hose vehicles; the trailer needs a towing vehicle
    {187: 0, 188: 0},  # TLF 3000 W, TLF 5000 W
    {162: 0, 163: HLF, 164: 5},  # RW-Schiene, HLF Schiene, AB-Schiene
    {114: 0, 115: 5, 116: 5},  # GW-Lüfter, trailer, container
    {126: 0, 127: 0, 125: 0, 128: 3, 129: 5},  # drones; those on an ELW are wanted as an ELW too
    {38: 0, 58: 0, 28: 3},  # KTW, RTW: an RTW is needed for the severe cases
    {150: 0, 149: 5},  # GW-Bergrettung, the one with a doctor
    {91: 0, 153: 0}, {81: 0, 82: 0}, {79: 0, 80: 0},  # rescue dogs, MEK, SEK
    {32: 0, 95: 0, 98: 3},  # FuStW, motorcycle, Zivilstreifenwagen
    {52: 0, 32: 3},  # prisoners: GefKw, FuStW
    {28: 0, 74: 5},  # RTW, NAW
    {31: 0, 157: 5},  # RTH, the one with a winch
    {29: 0, 74: 5, 31: HELICOPTER, 157: HELICOPTER, 149: HELICOPTER},  # doctors: NEF, NAW, RTH, mountain rescue
    {61: 0, 156: 5},  # police helicopter, the one with a winch
    {157: 0, 156: 5},  # winch: RTH, police helicopter
    {130: 0, 131: 0, 133: 0},  # care: GW-Bt, Bt-Kombi, Bt LKW
    {70: 0, 66: 0, 71: 5},  # boats: MZB, trailer, container
    {158: 0, 155: 5}, {110: 0, 111: 0},  # height rescue in the mountains, NEA50 of THW and fire service
]

# need (its first type) -> types to buy, the best one first; the next ones where no station has the people for it
TO_BUY = {
    0: (0, 89, 23),  # LF 20: most crew for 5,000 credits; the same price: MLF for six people, TLF 16/45 for three
    30: (30, 4),    # HLF 20 does the work of an LF as well; RW: three people instead of nine
    14: (11, 13),   # GW-L2-Wasser, SW 1000: the price of an SW 2000, but three people instead of six
    52: (32, 52),   # FuStW: also takes prisoners, costs less than a GefKw and patrols otherwise
    31: (157, 31),  # RTH: the one with a winch does everything the other one does
    61: (156, 61),  # police helicopter: the same
    187: (188, 187),  # TLF 5000 W: more water for the same price and crew
}


def extra_km(ids):
    """{type id: extra km} if all these types do the same job, None if their order matters."""
    return next((family for family in FAMILIES if len(ids) > 1 and set(ids) <= set(family)), None)


def to_buy(ids):
    """The types to buy for a need that all of `ids` fulfil, best one first."""
    return [i for i in TO_BUY.get(ids[0], ()) if i in ids] or [ids[0]]
