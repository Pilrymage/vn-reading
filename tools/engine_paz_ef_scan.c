// ef_fd PAZ key scanner: try every 32-byte window of a binary as a Blowfish key.
// Build: gcc -O2 -o tools/ef_key_scan.exe tools/ef_key_scan.c
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>

static uint32_t P[18] = {
 0x243F6A88,0x85A308D3,0x13198A2E,0x03707344,0xA4093822,0x299F31D0,0x082EFA98,0xEC4E6C89,
 0x452821E6,0x38D01377,0xBE5466CF,0x34E90C6C,0xC0AC29B7,0xC97C50DD,0x3F84D5B5,0xB5470917,
 0x9216D5D9,0x8979FB1B};
static uint32_t S0[256], S1[256], S2[256], S3[256];
static uint32_t P0[18];
static const uint32_t SP[4][256] = {{0}};
static uint32_t *SB[4] = {S0,S1,S2,S3};

#define F(x) (((S0[(x)>>24]+S1[((x)>>16)&0xFF])^S2[((x)>>8)&0xFF])+S3[(x)&0xFF])

static void enc(uint32_t *xl, uint32_t *xr){
  uint32_t l=*xl, r=*xr, t;
  l ^= P[0];
  for(int i=1;i<17;i+=2){ r ^= F(l) ^ P[i]; l ^= F(r) ^ P[i+1]; }
  r ^= P[17];
  *xl=r; *xr=l;
}
static void dec(uint32_t *xl, uint32_t *xr){
  uint32_t l=*xl, r=*xr;
  l ^= P[17];
  for(int i=16;i>0;i-=2){ r ^= F(l) ^ P[i]; l ^= F(r) ^ P[i-1]; }
  r ^= P[0];
  *xl=r; *xr=l;
}

static void init_key(const unsigned char *key, int klen){
  memcpy(P, P0, sizeof(P));
  int j=0;
  for(int i=0;i<18;i++){
    uint32_t w=((uint32_t)key[(j)%klen]<<24)|((uint32_t)key[(j+1)%klen]<<16)|
               ((uint32_t)key[(j+2)%klen]<<8)|(uint32_t)key[(j+3)%klen];
    P[i]^=w; j=(j+4)%klen;
  }
  uint32_t l=0,r=0;
  for(int i=0;i<18;i+=2){ enc(&l,&r); P[i]=l; P[i+1]=r; }
  for(int b=0;b<4;b++) for(int i=0;i<256;i+=2){ enc(&l,&r); SB[b][i]=l; SB[b][i+1]=r; }
}

static int plausible(const unsigned char *pt){
  uint32_t n = pt[0]|(pt[1]<<8)|(pt[2]<<16)|((uint32_t)pt[3]<<24);
  if(n<1 || n>0x8000) return 0;
  // filename: lowercase ascii / digits / _ - . then NUL within 8..64
  int k;
  for(k=4;k<68;k++){
    unsigned char c=pt[k];
    if(c==0) break;
    if(!((c>='a'&&c<='z')||(c>='0'&&c<='9')||c=='_'||c=='-'||c=='.')) return 0;
  }
  if(k<9||k>=68) return 0;
  return (int)n;
}

int main(int argc,char**argv){
  if(argc<3){ printf("usage: %s <bin> <tocfile> [step]\n", argv[0]); return 1; }
  // init S-boxes from the pi table (standard)
  static const uint32_t SBOX[4][256] = {
#include "engine_paz_ef_s.h"
  };
  for(int b=0;b<4;b++) for(int i=0;i<256;i++) SB[b][i]=SBOX[b][i];
  memcpy(P0,P,sizeof(P));

  FILE*f=fopen(argv[1],"rb"); if(!f){perror("bin");return 1;}
  fseek(f,0,SEEK_END); long bl=ftell(f); fseek(f,0,SEEK_SET);
  unsigned char *b=malloc(bl); fread(b,1,bl,f); fclose(f);
  FILE*g=fopen(argv[2],"rb"); if(!g){perror("toc");return 1;}
  unsigned char toc[4096]; int tl=(int)fread(toc,1,sizeof(toc),g); fclose(g);
  tl -= tl%8;
  int step = argc>3?atoi(argv[3]):1;
  printf("bin=%ld toc=%d step=%d\n",bl,tl,step);

  int found=0;
  for(long off=0; off+32<=bl; off+=step){
    for(int variant=0; variant<3; variant++){
      unsigned char key[32];
      memcpy(key,b+off,32);
      if(variant==1){ for(int i=0;i<32;i++) key[i]=b[off+31-i]; }
      else if(variant==2){ for(int i=0;i<32;i+=4){ key[i]=b[off+i+3];key[i+1]=b[off+i+2];key[i+2]=b[off+i+1];key[i+3]=b[off+i]; } }
      init_key(key,32);
      unsigned char pt[8];
      uint32_t l=toc[0]|(toc[1]<<8)|(toc[2]<<16)|((uint32_t)toc[3]<<24);
      uint32_t r=toc[4]|(toc[5]<<8)|(toc[6]<<16)|((uint32_t)toc[7]<<24);
      dec(&l,&r);
      pt[0]=l;pt[1]=l>>8;pt[2]=l>>16;pt[3]=l>>24;
      pt[4]=r;pt[5]=r>>8;pt[6]=r>>16;pt[7]=r>>24;
      if(plausible(pt)){
        // decrypt the full toc and verify more entries
        init_key(key,32);
        unsigned char full[4096]; memcpy(full,toc,tl);
        for(int o=0;o<tl;o+=8){
          uint32_t a=full[o]|(full[o+1]<<8)|(full[o+2]<<16)|((uint32_t)full[o+3]<<24);
          uint32_t c=full[o+4]|(full[o+5]<<8)|(full[o+6]<<16)|((uint32_t)full[o+7]<<24);
          dec(&a,&c);
          full[o]=a;full[o+1]=a>>8;full[o+2]=a>>16;full[o+3]=a>>24;
          full[o+4]=c;full[o+5]=c>>8;full[o+6]=c>>16;full[o+7]=c>>24;
        }
        printf("HIT off=0x%lx var=%d count=%d name=%.64s\n",off,variant,plausible(pt),full+4);
        printf("  key="); for(int i=0;i<32;i++) printf("%02x",key[i]); printf("\n");
        found++;
      }
    }
  }
  printf("found=%d\n",found);
  return 0;
}
