// The computer Fetchbox runs on, in a line (the footer, Settings > System): its system and
// version, and its kind of processor. Docker: said so (what it reports is the image's).
import { tx } from '#lib/i18n/index.svelte.ts';
import type { S } from './api.ts';

export function systemWords(h: S['HostInfo']): string {
	const name = h.install === 'docker' ? tx.os_in_docker : h.wsl_distro ? tx.os_in_wsl(h.os_label || h.wsl_distro) : h.os_label || h.os;
	return [name, h.arch].filter(Boolean).join(', ');
}

export function installWords(kind: string): string {
	return ({ desktop: tx.install_desktop, docker: tx.install_docker, package: tx.install_package, source: tx.install_source } as Record<string, string>)[kind] ?? kind;
}
