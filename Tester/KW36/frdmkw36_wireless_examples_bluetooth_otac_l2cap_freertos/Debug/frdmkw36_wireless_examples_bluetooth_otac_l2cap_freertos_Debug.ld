/*
 * GENERATED FILE - DO NOT EDIT
 * Copyright 2008-2013 Code Red Technologies Ltd,
 * Copyright 2013-2026 NXP
 * SPDX-License-Identifier: BSD-3-Clause
 * Generated linker script file for MKW36Z512xxx4
 * Created from linkscript.ldt by FMCreateLinkLibraries
 * Using Freemarker v2.3.30
 * MCUXpresso IDE v25.6 [Build 136] [2025-06-27] on Dec 14, 2026, 10:08:44 AM
 */

INCLUDE "frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos_Debug_library.ld"
INCLUDE "frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos_Debug_memory.ld"

ENTRY(ResetISR)

SECTIONS
{
     .text_Flash2 : ALIGN(4)
    {
       FILL(0xff)
        *(.text_Flash2) /* for compatibility with previous releases */
        *(.text_NVM_region) /* for compatibility with previous releases */
        *(.text.$Flash2)
        *(.text.$NVM_region)
        *(.text_Flash2.*) /* for compatibility with previous releases */
        *(.text_NVM_region.*) /* for compatibility with previous releases */
        *(.text.$Flash2.*)
        *(.text.$NVM_region.*)
        *(.rodata.$Flash2)
        *(.rodata.$NVM_region)
        *(.rodata.$Flash2.*)
        *(.rodata.$NVM_region.*)            } > NVM_region

    .text_Flash3 : ALIGN(4)
    {
       FILL(0xff)
        *(.text_Flash3) /* for compatibility with previous releases */
        *(.text_FREESCALE_PROD_DATA) /* for compatibility with previous releases */
        *(.text.$Flash3)
        *(.text.$FREESCALE_PROD_DATA)
        *(.text_Flash3.*) /* for compatibility with previous releases */
        *(.text_FREESCALE_PROD_DATA.*) /* for compatibility with previous releases */
        *(.text.$Flash3.*)
        *(.text.$FREESCALE_PROD_DATA.*)
        *(.rodata.$Flash3)
        *(.rodata.$FREESCALE_PROD_DATA)
        *(.rodata.$Flash3.*)
        *(.rodata.$FREESCALE_PROD_DATA.*)            } > FREESCALE_PROD_DATA

    /* MAIN TEXT SECTION */
    .text : ALIGN(4)
    {
        FILL(0xff)
        __vectors_start__ = ABSOLUTE(.) ;
        KEEP(*(.isr_vector))
        
        __BootFlags_Start__ = .;
        FILL(0xff)
        KEEP(*(.BootloaderFlags))
        
        /* Global Section Table */
        . = ALIGN(4) ;
        __section_table_start = .;
        __data_section_table = .;
        LONG(LOADADDR(.data));
        LONG(    ADDR(.data));
        LONG(  SIZEOF(.data));
        LONG(LOADADDR(.data_RAM2));
        LONG(    ADDR(.data_RAM2));
        LONG(  SIZEOF(.data_RAM2));
        __data_section_table_end = .;
        __bss_section_table = .;
        LONG(    ADDR(.bss));
        LONG(  SIZEOF(.bss));
        LONG(    ADDR(.bss_RAM2));
        LONG(  SIZEOF(.bss_RAM2));
        __bss_section_table_end = .;
        __section_table_end = . ;
        /* End of Global Section Table */

        *(.after_vectors*)

        /* Kinetis Flash Configuration data */
        . = 0x400 ;
        PROVIDE(__FLASH_CONFIG_START__ = .) ;
        KEEP(*(.FlashConfig))
        PROVIDE(__FLASH_CONFIG_END__ = .) ;
        ASSERT(!(__FLASH_CONFIG_START__ == __FLASH_CONFIG_END__), "Linker Flash Config Support Enabled, but no .FlashConfig section provided within application");
        /* End of Kinetis Flash Configuration data */
        
    } > PROGRAM_FLASH

    .text : ALIGN(4)
    {

            __start_VERSION_TAGS = .;
            KEEP(*(.VERSION_TAGS))
            __stop_VERSION_TAGS = .;
            /* NVM table section */
            __start_NVM_TABLE = .;
            KEEP(*(.NVM_TABLE))
            __stop_NVM_TABLE = .;

            *(.text*)

       *(.rodata .rodata.* .constdata .constdata.*)
       . = ALIGN(4);
    } > PROGRAM_FLASH
    /*
     * for exception handling/unwind - some Newlib functions (in common
     * with C++ and STDC++) use this.
     */
    .ARM.extab : ALIGN(4)
    {
        *(.ARM.extab* .gnu.linkonce.armextab.*)
    } > PROGRAM_FLASH

    .ARM.exidx : ALIGN(4)
    {
        __exidx_start = .;
        *(.ARM.exidx* .gnu.linkonce.armexidx.*)
        __exidx_end = .;
    } > PROGRAM_FLASH
 
    _etext = .;

    .NVM_region :
    {
        FILL(0xFFFFFFFF);
        . = ORIGIN(NVM_region) + LENGTH(NVM_region) - 1;
        BYTE(0xFF)
    } > NVM_region

    /* possible MTB section for RAM_VECTOR_TABLE */
    .mtb_buffer_RAM2 (NOLOAD) :
    {
        KEEP(*(.mtb.$RAM2*))
        KEEP(*(.mtb.$RAM_VECTOR_TABLE*))
    } > RAM_VECTOR_TABLE

    /* DATA section for RAM_VECTOR_TABLE */

    .data_RAM2 : ALIGN(4)
    {
        FILL(0xff)
        PROVIDE(__start_data_RAM2 = .) ;
        PROVIDE(__start_data_RAM_VECTOR_TABLE = .) ;
        *(.ramfunc.$RAM2)
        *(.ramfunc.$RAM_VECTOR_TABLE)
        *(.data.$RAM2)
        *(.data.$RAM_VECTOR_TABLE)
        *(.data.$RAM2.*)
        *(.data.$RAM_VECTOR_TABLE.*)
        . = ALIGN(4) ;
        PROVIDE(__end_data_RAM2 = .) ;
        PROVIDE(__end_data_RAM_VECTOR_TABLE = .) ;
     } > RAM_VECTOR_TABLE AT>PROGRAM_FLASH

    /* MAIN DATA SECTION */
    /* Default MTB section */
    .mtb_buffer_default (NOLOAD) :
    {
        KEEP(*(.mtb*))
    } > SRAM AT > SRAM
    .uninit_RESERVED (NOLOAD) : ALIGN(4)
    {
        _start_uninit_RESERVED = .;
        KEEP(*(.bss.$RESERVED*))
       . = ALIGN(4) ;
        _end_uninit_RESERVED = .;
    } > SRAM AT> SRAM

    /* Main DATA section (SRAM) */
    .data : ALIGN(4)
    {
       FILL(0xff)
       _data = . ;
       PROVIDE(__start_data_RAM = .) ;
       PROVIDE(__start_data_SRAM = .) ;
       *(vtable)
       *(.ramfunc*)
       KEEP(*(CodeQuickAccess))
       KEEP(*(DataQuickAccess))
       *(RamFunction)
       *(.data*)
       . = ALIGN(4) ;
       _edata = . ;
       PROVIDE(__end_data_RAM = .) ;
       PROVIDE(__end_data_SRAM = .) ;
    } > SRAM AT>PROGRAM_FLASH

    /* BSS section for RAM_VECTOR_TABLE */
    .bss_RAM2 (NOLOAD) : ALIGN(4)
    {
       PROVIDE(__start_bss_RAM2 = .) ;
       PROVIDE(__start_bss_RAM_VECTOR_TABLE = .) ;
       *(.bss.$RAM2)
       *(.bss.$RAM_VECTOR_TABLE)
       *(.bss.$RAM2.*)
       *(.bss.$RAM_VECTOR_TABLE.*)
       . = ALIGN (. != 0 ? 4 : 1) ; /* avoid empty segment */
       PROVIDE(__end_bss_RAM2 = .) ;
       PROVIDE(__end_bss_RAM_VECTOR_TABLE = .) ;
    } > RAM_VECTOR_TABLE AT> RAM_VECTOR_TABLE

    /* MAIN BSS SECTION */
    .bss (NOLOAD) : ALIGN(4)
    {
        _bss = .;
        PROVIDE(__start_bss_RAM = .) ;
        PROVIDE(__start_bss_SRAM = .) ;
        *(.bss*)
        *(COMMON)
        . = ALIGN(4) ;
        _ebss = .;
        PROVIDE(__end_bss_RAM = .) ;
        PROVIDE(__end_bss_SRAM = .) ;
        PROVIDE(end = .);
    } > SRAM AT> SRAM

    /* NOINIT section for RAM_VECTOR_TABLE */
    .noinit_RAM2 (NOLOAD) : ALIGN(4)
    {
       PROVIDE(__start_noinit_RAM2 = .) ;
       PROVIDE(__start_noinit_RAM_VECTOR_TABLE = .) ;
       *(.noinit.$RAM2)
       *(.noinit.$RAM_VECTOR_TABLE)
       *(.noinit.$RAM2.*)
       *(.noinit.$RAM_VECTOR_TABLE.*)
       . = ALIGN(4) ;
       PROVIDE(__end_noinit_RAM2 = .) ;
       PROVIDE(__end_noinit_RAM_VECTOR_TABLE = .) ;
    } > RAM_VECTOR_TABLE AT> RAM_VECTOR_TABLE

    /* DEFAULT NOINIT SECTION */
    .noinit (NOLOAD): ALIGN(4)
    {
        _noinit = .;
        PROVIDE(__start_noinit_RAM = .) ;
        PROVIDE(__start_noinit_SRAM = .) ;
       *(NOINIT)
        *(.noinit*)
         . = ALIGN(4) ;
        _end_noinit = .;
       PROVIDE(__end_noinit_RAM = .) ;
       PROVIDE(__end_noinit_SRAM = .) ;        
    } > SRAM AT> SRAM

    /* Reserve and place Heap within memory map */
    _HeapSize = 0x0;
    .heap (NOLOAD) :  ALIGN(4)
    {
        _pvHeapStart = .;
        . += _HeapSize;
        . = ALIGN(4);
        _pvHeapLimit = .;
    } > SRAM

     _StackSize = 0x400;
     /* Reserve space in memory for Stack */
    .heap2stackfill (NOLOAD) :
    {
        . += _StackSize;
    } > SRAM
    /* Locate actual Stack in memory map */
    .stack ORIGIN(SRAM) + LENGTH(SRAM) - _StackSize - 0 (NOLOAD) :  ALIGN(4)
    {
        _vStackBase = .;
        . = ALIGN(4);
        _vStackTop = . + _StackSize;
    } > SRAM

    /* Provide basic symbols giving location and size of main text
     * block, including initial values of RW data sections. Note that
     * these will need extending to give a complete picture with
     * complex images (e.g multiple Flash banks).
     */
    _image_start = LOADADDR(.text);
    _image_end = LOADADDR(.data) + SIZEOF(.data);
    _image_size = _image_end - _image_start;

    /* Linker Symbols */
    _RAM_START_ = 0x1FFFC000;
    _RAM_END_ = 0x2000BFFF;
    
    __RAM_VECTOR_TABLE_SIZE_BYTES = 192;
    __VECTOR_RAM = __base_RAM_VECTOR_TABLE;
    __VECTOR_TABLE = __base_PROGRAM_FLASH;

    INT_STORAGE_SECTOR_SIZE = 0x800;
    INT_STORAGE_START = DEFINED(__base_INT_STORAGE) ? __base_INT_STORAGE : 0;
    INT_STORAGE_END =  DEFINED(__top_INT_STORAGE) ? __top_INT_STORAGE : 0;
    INT_STORAGE_SIZE = INT_STORAGE_END - INT_STORAGE_START;
    
    NV_STORAGE_START_ADDRESS = DEFINED(__base_NVM_region) ? __base_NVM_region : 0;
    NV_STORAGE_END_ADDRESS = DEFINED(__top_NVM_region) ? __top_NVM_region : 0;
    NV_STORAGE_SECTOR_SIZE = 0x800;
    NV_STORAGE_MAX_SECTORS = (NV_STORAGE_END_ADDRESS - NV_STORAGE_START_ADDRESS) / NV_STORAGE_SECTOR_SIZE;

    FREESCALE_PROD_DATA_BASE_ADDR = __base_FREESCALE_PROD_DATA;
}