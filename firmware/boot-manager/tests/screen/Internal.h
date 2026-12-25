// SPDX-License-Identifier: BSD-2-Clause-Patent
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <assert.h>
#include <stdarg.h>
#include <stdint.h>
#include <stddef.h>
#include <strings.h>
#include <wchar.h>
#define STATIC static
#define CONST const
#define IN
#define OUT
#define BOOLEAN int
#define VOID void
#define FALSE 0
#define TRUE 1
#define ARRAY_SIZE(x) (sizeof(x)/sizeof(*(x)))
#define StrCmp wcscmp
#define AsciiStriCmp strcasecmp
typedef uint8_t UINT8;
typedef uint16_t UINT16;
typedef uint32_t UINT32;
typedef int8_t INT8;
typedef size_t UINTN;
typedef ptrdiff_t INTN;
typedef wchar_t CHAR16;
enum {EfiBltVideoFill, EfiBltBufferToVideo, UniXNUUiGraphics, UniXNUThemePicker, UniXNUEntryAction,
      UniXNUActionReset, UniXNUActionShutdown, UniXNUActionFastboot, UniXNUActionTools, UniXNUActionExit};
typedef struct { UINT8 Blue, Green, Red, Reserved; } EFI_GRAPHICS_OUTPUT_BLT_PIXEL;
typedef struct gop {
  void (*Blt)(struct gop *,EFI_GRAPHICS_OUTPUT_BLT_PIXEL *,int,UINTN,UINTN,UINTN,UINTN,UINTN,UINTN,UINTN);
} EFI_GRAPHICS_OUTPUT_PROTOCOL;
typedef struct {const char *Id;const CHAR16 *Title; int Type,Action;} UNIXNU_ENTRY;
typedef struct {UINTN EntryCount; UNIXNU_ENTRY Entries[8]; UINT8 Lang; const CHAR16 *Title;
                char Error[8],Notice[8]; UINTN FallbackTimeout;} UNIXNU_CONFIG;
typedef struct {EFI_GRAPHICS_OUTPUT_PROTOCOL *Gop; int Mode, Theme, Portrait;
                UINTN Width, Height, VisibleRows; CHAR16 Notice[160];} UNIXNU_UI;
static wchar_t text[256];
static void UnicodeSPrint(wchar_t *buf,size_t bytes,const wchar_t *fmt,...) {
  va_list ap;
  va_start(ap, fmt);
  wchar_t f[256];size_t n=0;
  for (size_t i=0;fmt[i];i++) {
    if (i && fmt[i-1]=='%' && fmt[i]=='s') f[n++]='l';
    f[n++]=fmt[i];
  }
  f[n]=0;
  int len=vswprintf(buf,bytes/sizeof(*buf),f,ap);
  assert(len>=0 && len<256);
  wcscpy(text,buf);
  va_end(ap);
}
#define UnicodeSPrintAsciiFormat(b,n,f,s) swprintf(b,n/sizeof(*b),L"%hs",s)
