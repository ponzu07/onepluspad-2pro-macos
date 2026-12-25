// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "../../UiPicker.c"
enum { W=3392, H=2400 };
typedef EFI_GRAPHICS_OUTPUT_BLT_PIXEL Pixel;
static Pixel fb[H][W];
static void blt(struct gop *g,Pixel *buf,int kind,UINTN sx,UINTN sy,UINTN x,UINTN y,UINTN w,UINTN h,UINTN pitch) {
  assert(g && !sx && !sy && x+w<=W && y+h<=H);
  for (unsigned j=0;j<h;j++)
    for (unsigned i=0;i<w;i++) fb[y+j][x+i]=buf[kind==EfiBltVideoFill?0:j*pitch/sizeof(*buf)+i];
}
static unsigned long card(unsigned idx) {
  struct picker_slot p=mLay.slots[idx];
  unsigned long sum=0;
  for (unsigned y=p.y;y<p.y+p.h;y++)
    for (unsigned x=p.x;x<p.x+p.w;x++) sum=sum*31+fb[y][x].Red;
  return sum;
}
int main(void) {
  EFI_GRAPHICS_OUTPUT_PROTOCOL g={blt};
  UNIXNU_UI ui={.Gop=&g,.Mode=UniXNUUiGraphics,.Theme=UniXNUThemePicker,.Width=W,.Height=H};
  UNIXNU_CONFIG c={.Title=L"UniXNU",.EntryCount=6,.FallbackTimeout=30,.Entries={
    {"macos",L"macOS",0,0},{"android",L"Android",0,0},{"installer",L"Install and update",0,0},
    {"restart",L"Restart",UniXNUEntryAction,UniXNUActionReset},
    {"off",L"Power off",UniXNUEntryAction,UniXNUActionShutdown},
    {"fastboot",L"Fastboot",UniXNUEntryAction,UniXNUActionFastboot}}};
  UniXNUUiPickerInit(&c,&ui);
  assert(UniXNUUiPickerIsActive(&ui));
  UniXNUUiPickerDrawFrame(&ui,&c);
  for (size_t i=0;i<mLay.count;i++) UniXNUUiPickerDrawEntry(&ui,&c,i,i==0);
  unsigned long first=card(2),selected=card(0),last=first;
  const wchar_t *expected[]={L"安装与更新",L"インストールと更新",L"Install and update"};
  for(unsigned k=0;k<3;k++){
    UniXNUUiPickerToggleLang(&ui,&c,0);
    assert(card(2)!=last && card(0)==selected);
    last=card(2);
    UINTN icon;
    assert(!wcscmp(SlotLabel(&c,2,&icon),expected[k]));
    UniXNUUiPickerDrawCountdown(&ui,&c,2,FALSE,TRUE,5000);
    assert(wcsstr(text,expected[k]) && wcsstr(text,L"5"));
    if(k==1) {
      assert(!wcscmp(UniXNUUiPickerCancelStr(),L"キャンセル"));
      UniXNUUiPickerDrawCountdown(&ui,&c,0,FALSE,TRUE,-1);
      assert(wcsstr(text,L"30秒間操作がないと自動進行"));
      UniXNUUiPickerDrawCountdown(&ui,&c,0,TRUE,TRUE,5000);
      assert(!wcscmp(text,L"5秒後にFastbootに移るか、電源を切ります"));
      UniXNUUiPickerDrawCountdown(&ui,&c,0,FALSE,TRUE,5000);
      assert(!wcscmp(text,L"5秒後にmacOSを起動します"));
      FILE *f=fopen("ja.bgra","wb");
      assert(f && fwrite(fb,1,sizeof(fb),f)==sizeof(fb));
      fclose(f);
    }
  }
  assert(first==last && mLang==0);
  puts("picker render PASS");
}
