/*
 * GENERATED FILE - DO NOT EDIT
 * Copyright 2008-2013 Code Red Technologies Ltd,
 * Copyright 2013-2026 NXP
 * SPDX-License-Identifier: BSD-3-Clause
 * Generated linker script file for MKW36Z512xxx4
 * Created from memory.ldt by FMCreateLinkMemory
 * Using Freemarker v2.3.30
 * MCUXpresso IDE v25.6 [Build 136] [2025-06-27] on Dec 16, 2026, 10:02:45 AM
 */

MEMORY
{
  /* Define each memory region */
  PROGRAM_FLASH (rx) : ORIGIN = 0x2000, LENGTH = 0x79800 /* 486K bytes (alias Flash) */  
  NVM_region (rx) : ORIGIN = 0x7b800, LENGTH = 0x4000 /* 16K bytes (alias Flash2) */  
  FREESCALE_PROD_DATA (rx) : ORIGIN = 0x7f800, LENGTH = 0x800 /* 2K bytes (alias Flash3) */  
  SRAM (rwx) : ORIGIN = 0x1fffc0c0, LENGTH = 0xff40 /* 65344 bytes (alias RAM) */  
  RAM_VECTOR_TABLE (rwx) : ORIGIN = 0x1fffc000, LENGTH = 0xc0 /* 192 bytes (alias RAM2) */  
}

  /* Define a symbol for the top of each memory region */
  __base_PROGRAM_FLASH = 0x2000  ; /* PROGRAM_FLASH */  
  __base_Flash = 0x2000 ; /* Flash */  
  __top_PROGRAM_FLASH = 0x2000 + 0x79800 ; /* 486K bytes */  
  __top_Flash = 0x2000 + 0x79800 ; /* 486K bytes */  
  __base_NVM_region = 0x7b800  ; /* NVM_region */  
  __base_Flash2 = 0x7b800 ; /* Flash2 */  
  __top_NVM_region = 0x7b800 + 0x4000 ; /* 16K bytes */  
  __top_Flash2 = 0x7b800 + 0x4000 ; /* 16K bytes */  
  __base_FREESCALE_PROD_DATA = 0x7f800  ; /* FREESCALE_PROD_DATA */  
  __base_Flash3 = 0x7f800 ; /* Flash3 */  
  __top_FREESCALE_PROD_DATA = 0x7f800 + 0x800 ; /* 2K bytes */  
  __top_Flash3 = 0x7f800 + 0x800 ; /* 2K bytes */  
  __base_SRAM = 0x1fffc0c0  ; /* SRAM */  
  __base_RAM = 0x1fffc0c0 ; /* RAM */  
  __top_SRAM = 0x1fffc0c0 + 0xff40 ; /* 65344 bytes */  
  __top_RAM = 0x1fffc0c0 + 0xff40 ; /* 65344 bytes */  
  __base_RAM_VECTOR_TABLE = 0x1fffc000  ; /* RAM_VECTOR_TABLE */  
  __base_RAM2 = 0x1fffc000 ; /* RAM2 */  
  __top_RAM_VECTOR_TABLE = 0x1fffc000 + 0xc0 ; /* 192 bytes */  
  __top_RAM2 = 0x1fffc000 + 0xc0 ; /* 192 bytes */  
