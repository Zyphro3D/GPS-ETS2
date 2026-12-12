// Essai de build/launcher/maj.h sur un vrai Windows, dans un dossier temporaire : maj_essai.exe <dossier vide>. Code 0 = tout passe.
// Compilation : build/.cache/cc/.venv/bin/python -m ziglang c++ -target x86_64-windows-gnu -std=c++17 -municode tests/maj_essai.cc -o build/compiled/maj_essai.exe -luser32
#include "../build/launcher/maj.h"
#include <stdio.h>
static std::wstring D;
static int rates = 0;
static void ecrire(const std::wstring &p, const char *t) { maj_ecrire(D + L"\\" + p, t); }
static std::string lire(const std::wstring &p) {
  HANDLE f = CreateFileW((D + L"\\" + p).c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr, OPEN_EXISTING, 0, nullptr);
  if (f == INVALID_HANDLE_VALUE) return "(absent)";
  char b[64]; DWORD n = 0; ReadFile(f, b, 64, &n, nullptr); CloseHandle(f);
  return std::string(b, n);
}
static void vrai(bool ok, const char *quoi) { printf("%s %s\n", ok ? "ok   " : "RATE ", quoi); if (!ok) rates++; }
static void version(const std::wstring &base, const char *v) {
  CreateDirectoryW((D + L"\\" + base).c_str(), nullptr);
  CreateDirectoryW((D + L"\\" + base + L"\\app").c_str(), nullptr);
  ecrire(base + L"\\app\\v.txt", v); ecrire(base + L"\\ZGPS.exe", v);
}
static bool est(const char *v) { return lire(L"app\\v.txt") == v && lire(L"ZGPS.exe") == v; }
static void cas(const wchar_t *nom) {  // dossier neuf par cas : version 1 installée, version 2 prête
  static std::wstring racine = D;
  D = racine + L"\\" + nom; CreateDirectoryW(D.c_str(), nullptr);
  version(L".", "1"); CreateDirectoryW((D + L"\\donnees").c_str(), nullptr); ecrire(L"donnees\\a.txt", "joueur");
  CreateDirectoryW((D + L"\\maj").c_str(), nullptr); version(L"maj\\nouveau", "2"); ecrire(L"maj\\nouveau\\neuf.txt", "2");
}
int wmain(int c, wchar_t **v) {
  if (c < 2) return 2;
  D = v[1];
  cas(L"a");
  vrai(!maj_au_lancement(D) && est("1"), "sans échange commencé, rien ne bouge au lancement");
  vrai(maj_appliquer(D) && est("2") && lire(L"neuf.txt") == "2", "échange : version 2 en place");
  vrai(lire(L"donnees\\a.txt") == "joueur" && lire(L"maj\\ancien\\ZGPS.exe") == "1", "données gardées, version 1 de côté");
  vrai(!maj_au_lancement(D) && est("2"), "premier lancement : laissé à la version 2");
  vrai(maj_au_lancement(D) && est("1") && lire(L"maj\\echec\\app\\v.txt") == "2", "jamais démarrée : second lancement, version 1 remise");
  vrai(!maj_au_lancement(D) && est("1"), "puis plus rien à faire");
  cas(L"b"); maj_appliquer(D); maj_valider(D);
  vrai(!maj_au_lancement(D) && !maj_au_lancement(D) && est("2"), "version démarrée : gardée");
  cas(L"c"); ecrire(L"maj\\echange.txt", ""); CreateDirectoryW((D + L"\\maj\\ancien").c_str(), nullptr);
  MoveFileW((D + L"\\app").c_str(), (D + L"\\maj\\ancien\\app").c_str());
  vrai(maj_au_lancement(D) && est("2"), "coupure entre deux déplacements : échange repris");
  cas(L"d");
  HANDLE h = CreateFileW((D + L"\\ZGPS.exe").c_str(), GENERIC_READ, 0, nullptr, OPEN_EXISTING, 0, nullptr);
  vrai(!maj_appliquer(D), "fichier verrouillé : échange refusé");
  CloseHandle(h);
  vrai(est("1") && !maj_en_essai(D) && lire(L"maj\\echange.txt") == "(absent)", "et version 1 entièrement remise");
  printf("%d raté(s)\n", rates);
  return rates ? 1 : 0;
}
