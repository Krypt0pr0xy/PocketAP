cmake_minimum_required(VERSION 3.22.1)
project(pocketap C)
set(TP ${CMAKE_CURRENT_SOURCE_DIR}/../../../../third_party)
get_filename_component(REPO_ROOT ${CMAKE_CURRENT_SOURCE_DIR}/../../../.. ABSOLUTE)
add_compile_options(-O2 -ffile-prefix-map=${REPO_ROOT}=.)

# libusb (LGPL-2.1): opens the stick from the file descriptor Android's UsbManager grants
add_library(usb1 STATIC
    ${TP}/libusb/libusb/core.c ${TP}/libusb/libusb/descriptor.c ${TP}/libusb/libusb/hotplug.c
    ${TP}/libusb/libusb/io.c ${TP}/libusb/libusb/sync.c ${TP}/libusb/libusb/strerror.c
    ${TP}/libusb/libusb/os/linux_usbfs.c ${TP}/libusb/libusb/os/linux_netlink.c
    ${TP}/libusb/libusb/os/events_posix.c ${TP}/libusb/libusb/os/threads_posix.c)
target_include_directories(usb1 PUBLIC ${TP}/libusb/libusb PRIVATE ${TP}/libusb/android ${CMAKE_CURRENT_SOURCE_DIR}/gen)
target_compile_options(usb1 PRIVATE -w)
target_link_libraries(usb1 log)

# librtlsdr (GPL-2.0-or-later), with rtlsdr_open_fd for Android (no root)
add_library(rtlsdr STATIC
    ${TP}/rtl-sdr/src/librtlsdr.c ${TP}/rtl-sdr/src/tuner_e4k.c ${TP}/rtl-sdr/src/tuner_fc0012.c
    ${TP}/rtl-sdr/src/tuner_fc0013.c ${TP}/rtl-sdr/src/tuner_fc2580.c ${TP}/rtl-sdr/src/tuner_r82xx.c)
target_include_directories(rtlsdr PUBLIC ${TP}/rtl-sdr/include)
target_compile_definitions(rtlsdr PRIVATE DETACH_KERNEL_DRIVER=1 rtlsdr_STATIC)
target_compile_options(rtlsdr PRIVATE -w)
target_link_libraries(rtlsdr usb1)

add_library(pocketap SHARED rtl_jni.c)
target_compile_definitions(pocketap PRIVATE rtlsdr_STATIC)
target_link_libraries(pocketap rtlsdr log)
target_link_options(pocketap PRIVATE "-Wl,-z,max-page-size=16384")
