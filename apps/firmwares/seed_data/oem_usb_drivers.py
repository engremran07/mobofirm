"""Official OEM USB-driver source records for the phone and tablet catalog."""

from __future__ import annotations

from .types import DriverSeed

_OEM_DRIVER_SOURCES: tuple[tuple[str, str, str, tuple[str, ...], str], ...] = (
    (
        "google-usb-driver",
        "Google USB Driver",
        "https://developer.android.com/studio/run/win-usb",
        ("google",),
        (
            "Google's Windows USB driver for supported devices. Install it through "
            "Android Studio's SDK Manager; no separate download is catalogued."
        ),
    ),
    (
        "acer-usb-driver-source",
        "Acer USB driver support",
        "https://www.acer.com/worldwide/support/",
        ("acer",),
        (
            "Acer's official support page, listed by Android's OEM driver directory. "
            "Verify device and operating-system availability; no direct download is "
            "catalogued."
        ),
    ),
    (
        "alcatel-usb-driver-source",
        "Alcatel USB driver support",
        "https://www.alcatelmobile.com/legacy/support/software-drivers/",
        ("tct-alcatel",),
        (
            "Alcatel's official support page, listed by Android's OEM driver "
            "directory. Verify device availability; no direct download is catalogued."
        ),
    ),
    (
        "asus-usb-driver-source",
        "ASUS USB driver support",
        "https://www.asus.com/support/Download-Center/",
        ("asus",),
        (
            "ASUS's official download center, listed by Android's OEM driver "
            "directory. Select the exact device and operating system; no direct "
            "download is catalogued."
        ),
    ),
    (
        "dell-usb-driver-source",
        "Dell Android USB driver support",
        "https://www.dell.com/support",
        ("dell",),
        (
            "Dell's official support page, referenced by Android's OEM driver "
            "directory. Phone and tablet support is legacy; check exact-device "
            "availability. No direct download is catalogued."
        ),
    ),
    (
        "fcnt-usb-driver-source",
        "FCNT USB driver support",
        "https://www.fcnt.com/support/develop/#anc-03",
        ("fcnt",),
        (
            "FCNT's official developer support page, listed by Android's OEM driver "
            "directory. Availability is device-specific; no direct download is "
            "catalogued."
        ),
    ),
    (
        "htc-usb-driver-source",
        "HTC USB driver support",
        "https://www.htc.com/support",
        ("htc",),
        (
            "HTC's official support page, listed by Android's OEM driver directory. "
            "Legacy device support varies; no direct download is catalogued."
        ),
    ),
    (
        "huawei-usb-driver-source",
        "Huawei USB driver support",
        "https://consumer.huawei.com/en/support/index.htm",
        ("huawei",),
        (
            "Huawei's official consumer support page, listed by Android's OEM driver "
            "directory. Check device and regional availability; no direct download "
            "is catalogued."
        ),
    ),
    (
        "kyocera-usb-driver-source",
        "Kyocera USB driver support",
        "https://kyoceramobile.com/support/drivers/",
        ("kyocera",),
        (
            "Kyocera's official driver support page, listed by Android's OEM driver "
            "directory. The page may restrict automated access; verify device and "
            "driver availability."
        ),
    ),
    (
        "lenovo-usb-driver-source",
        "Lenovo USB driver support",
        "https://support.lenovo.com/us/en/GlobalProductSelector",
        ("lenovo",),
        (
            "Lenovo's official product support selector, listed by Android's OEM "
            "driver directory. Choose the exact device; no direct download is "
            "catalogued."
        ),
    ),
    (
        "lg-usb-driver-source",
        "LG USB driver support",
        "https://www.lg.com/us/support/software-firmware",
        ("lge",),
        (
            "LG's official software and firmware support page, listed by Android's "
            "OEM driver directory. Smartphone support is legacy and varies by model "
            "and region; no direct download is catalogued."
        ),
    ),
    (
        "motorola-usb-driver-source",
        "Motorola USB driver support",
        "https://motorola-global-portal.custhelp.com/app/answers/detail/a_id/88481",
        ("motorola",),
        (
            "Motorola's official driver support page, listed by Android's OEM driver "
            "directory. Check model eligibility; no direct download is catalogued."
        ),
    ),
    (
        "samsung-usb-driver",
        "Samsung Android USB Driver",
        "https://developer.samsung.com/android-usb-driver",
        ("samsung",),
        (
            "Samsung's official Windows USB driver page for supported Galaxy devices. "
            "Use the publisher's package and instructions for the exact device."
        ),
    ),
    (
        "sony-usb-driver-source",
        "Sony Xperia USB driver support",
        "https://developer.sonymobile.com/downloads/drivers/",
        ("sony", "sony-ericsson"),
        (
            "Sony's official driver resource, listed by Android's OEM driver "
            "directory. The listing is legacy; check current model support and "
            "availability before use."
        ),
    ),
    (
        "toshiba-usb-driver-source",
        "Toshiba Android USB driver support (legacy)",
        "https://support.toshiba.com/sscontent?docId=4001814",
        ("toshiba",),
        (
            "Toshiba's legacy support page, referenced by Android's OEM driver "
            "directory. Phone and tablet support may no longer be available; no "
            "direct download is catalogued."
        ),
    ),
    (
        "xiaomi-usb-driver-source",
        "Xiaomi USB driver support",
        (
            "https://web.vip.miui.com/page/info/mio/mio/detail"
            "?postId=18464849&app_version=dev.20051"
        ),
        ("xiaomi", "redmi", "poco"),
        (
            "Xiaomi's official community driver resource, listed by Android's OEM "
            "driver directory. Verify device and package availability; no direct "
            "download is catalogued."
        ),
    ),
)


OEM_USB_DRIVER_SEEDS: tuple[DriverSeed, ...] = tuple(
    DriverSeed(
        slug=slug,
        name=name,
        source_url=official_url,
        brands=brands,
        description=description,
    )
    for slug, name, official_url, brands, description in _OEM_DRIVER_SOURCES
)
