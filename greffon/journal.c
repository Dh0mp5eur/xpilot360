#include "journal.h"

#include <stdbool.h>
#include <stddef.h>

#include "xpilot.h"
#include "xsdk/kernel.h"

static const char JOURNAL[] = XPILOT_DOSSIER "\\xpilot360.log";
static bool ouvert;

void journal_ouvrir(void)
{
	xsdk_plugin_log_open(JOURNAL);
	ouvert = true;
}

void journal_vider(void)
{
	if (!ouvert)
		return;
	const ANSI_STRING nom = {.length = sizeof JOURNAL - 1, .maximum_length = sizeof JOURNAL, .pointer = JOURNAL};
	const OBJECT_ATTRIBUTES attributs = {.name = &nom};
	IO_STATUS_BLOCK bloc;
	HANDLE fichier;
	if (!NT_SUCCESS(NtCreateFile(&fichier, GENERIC_WRITE | SYNCHRONIZE, &attributs, &bloc, NULL, FILE_ATTRIBUTE_NORMAL,
			FILE_SHARE_READ, FILE_OPEN, FILE_SYNCHRONOUS_IO_NONALERT | FILE_NON_DIRECTORY_FILE)))
		return;
	(void)NtFlushBuffersFile(fichier, &bloc);
	(void)NtClose(fichier);
}
