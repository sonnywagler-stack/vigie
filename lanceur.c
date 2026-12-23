/* Lanceur natif : exécute Python à l'intérieur de Vigie.app.
 *
 * Avec un simple script, macOS voit un processus « Python » et non Vigie :
 * l'élément de la barre des menus n'apparaît pas.
 * PYLIB est le chemin de la bibliothèque Python, fourni par installer.sh. */
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>

int main(int argc, char **argv) {
    const char *maison = getenv("HOME");
    char python[2048], script[2048], journal[2048];
    if (!maison) return 1;
    snprintf(python, sizeof python, "%s/Library/Application Support/Vigie/venv/bin/python", maison);
    snprintf(script, sizeof script, "%s/Library/Application Support/Vigie/app/lancer.py", maison);
    snprintf(journal, sizeof journal, "%s/Library/Application Support/Vigie/journal.txt", maison);
    freopen(journal, "w", stdout);
    freopen(journal, "a", stderr);

    void *lib = dlopen(PYLIB, RTLD_NOW | RTLD_GLOBAL);
    int (*lancer)(int, char **) = lib ? (int (*)(int, char **))dlsym(lib, "Py_BytesMain") : NULL;
    if (!lancer) {
        fprintf(stderr, "Python introuvable (%s). Relancez installer.sh.\n", dlerror());
        return 1;
    }
    /* argv[0] désigne l'environnement de Vigie : Python y trouve ses modules. */
    char **args = calloc((size_t)argc + 2, sizeof *args);
    if (!args) return 1;
    args[0] = python;
    args[1] = script;
    for (int i = 1; i < argc; i++) args[i + 1] = argv[i];
    return lancer(argc + 1, args);
}
