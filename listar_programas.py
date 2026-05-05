"""
listar_programas.py
--------------------
Lista TODOS os programas instalados no sistema e gera um PDF com o relatório.
Inclui: programas tradicionais (.exe), apps da Microsoft Store (UWP/MSIX),
        aplicativos portáteis listados no registro e pacotes do winget.

Compatível com: Windows, macOS e Linux.

Dependências:
    pip install reportlab
"""

import sys
import platform
import subprocess
from datetime import datetime

from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.units import cm
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, HRFlowable
)


# ─────────────────────────────────────────────
#  1. COLETA DOS PROGRAMAS — WINDOWS
# ─────────────────────────────────────────────

def _read_uninstall_key(hive, reg_path, source_tag):
    """Lê uma chave Uninstall do registro e retorna lista de tuplas."""
    import winreg
    programs = []
    try:
        key = winreg.OpenKey(hive, reg_path)
        for i in range(winreg.QueryInfoKey(key)[0]):
            try:
                subkey_name = winreg.EnumKey(key, i)
                subkey = winreg.OpenKey(key, subkey_name)
                try:
                    name = winreg.QueryValueEx(subkey, "DisplayName")[0].strip()
                    if not name:
                        continue
                    try:
                        version = winreg.QueryValueEx(subkey, "DisplayVersion")[0].strip()
                    except FileNotFoundError:
                        version = "—"
                    try:
                        publisher = winreg.QueryValueEx(subkey, "Publisher")[0].strip()
                    except FileNotFoundError:
                        publisher = "—"
                    programs.append((name, version, publisher, source_tag))
                except FileNotFoundError:
                    pass
                finally:
                    winreg.CloseKey(subkey)
            except OSError:
                pass
        winreg.CloseKey(key)
    except OSError:
        pass
    return programs


def get_traditional_programs_windows():
    """Programas classicos instalados via .exe/.msi (registro Uninstall)."""
    import winreg
    programs = []
    for path in [
        r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
        r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
    ]:
        programs += _read_uninstall_key(
            winreg.HKEY_LOCAL_MACHINE, path, "Programa Tradicional"
        )
    programs += _read_uninstall_key(
        winreg.HKEY_CURRENT_USER,
        r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
        "Programa Tradicional (usuario)"
    )
    return programs


def get_store_apps_windows():
    """
    Apps da Microsoft Store e pacotes MSIX/UWP.
    Usa PowerShell Get-AppxPackage — nao precisa de privilégios especiais.
    """
    programs = []
    try:
        cmd = [
            "powershell", "-NoProfile", "-NonInteractive", "-Command",
            (
                "Get-AppxPackage -AllUsers | "
                "Select-Object Name, Version, Publisher | "
                "ConvertTo-Csv -NoTypeInformation"
            )
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        lines = result.stdout.strip().splitlines()
        if len(lines) > 1:
            for line in lines[1:]:
                parts = [p.strip('"') for p in line.split('","')]
                if len(parts) >= 1 and parts[0]:
                    name      = parts[0]
                    version   = parts[1] if len(parts) > 1 and parts[1] else "—"
                    publisher = parts[2] if len(parts) > 2 and parts[2] else "—"
                    # Simplifica nome UWP (ex.: Microsoft.WindowsCalculator -> WindowsCalculator)
                    display = name.split(".")[-1] if "." in name else name
                    programs.append((display, version, publisher, "Microsoft Store / UWP"))
    except Exception as e:
        print(f"  Aviso: nao foi possivel listar apps da Store: {e}")
    return programs


def get_winget_programs_windows():
    """
    Tenta usar o winget para capturar apps extras nao listados no registro.
    """
    programs = []
    try:
        result = subprocess.run(
            ["winget", "list", "--accept-source-agreements"],
            capture_output=True, text=True, timeout=60,
            encoding="utf-8", errors="replace"
        )
        lines = result.stdout.splitlines()
        sep_idx = next(
            (i for i, l in enumerate(lines)
             if l.strip() and set(l.strip()) <= {"-", " "} and len(l.strip()) > 5),
            None
        )
        if sep_idx is not None:
            for line in lines[sep_idx + 1:]:
                name = line[:50].strip()
                rest = line[50:].split()
                version = rest[0] if rest else "—"
                if name:
                    programs.append((name, version, "—", "winget"))
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass
    return programs


def get_programs_windows():
    """Agrega todas as fontes Windows e remove duplicatas pelo nome."""
    print("  -> Lendo programas tradicionais (registro)...")
    traditional = get_traditional_programs_windows()

    print("  -> Lendo apps da Microsoft Store (UWP/MSIX)...")
    store = get_store_apps_windows()

    print("  -> Tentando listar via winget...")
    winget_list = get_winget_programs_windows()

    all_programs = traditional + store + winget_list

    seen = set()
    unique = []
    for item in all_programs:
        key = item[0].lower()
        if key not in seen:
            seen.add(key)
            unique.append(item)

    return sorted(unique, key=lambda x: x[0].lower())


# ─────────────────────────────────────────────
#  2. COLETA — macOS
# ─────────────────────────────────────────────

def get_programs_macos():
    programs = []
    result = subprocess.run(["ls", "/Applications"], capture_output=True, text=True)
    for line in result.stdout.splitlines():
        if line.endswith(".app"):
            programs.append((line.replace(".app", ""), "—", "—", "/Applications"))
    try:
        brew = subprocess.run(["brew", "list", "--versions"], capture_output=True, text=True)
        for line in brew.stdout.splitlines():
            parts = line.split()
            if parts:
                programs.append((parts[0], parts[1] if len(parts) > 1 else "—", "Homebrew", "Homebrew"))
    except FileNotFoundError:
        pass
    seen = set()
    unique = []
    for item in programs:
        key = item[0].lower()
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return sorted(unique, key=lambda x: x[0].lower())


# ─────────────────────────────────────────────
#  3. COLETA — Linux
# ─────────────────────────────────────────────

def get_programs_linux():
    programs = []
    try:
        result = subprocess.run(
            ["dpkg-query", "-W", "-f=${Package}\t${Version}\t${Maintainer}\n"],
            capture_output=True, text=True
        )
        if result.returncode == 0:
            for line in result.stdout.splitlines():
                parts = line.split("\t")
                name = parts[0] if parts else "—"
                version = parts[1] if len(parts) > 1 else "—"
                maintainer = parts[2].split("<")[0].strip() if len(parts) > 2 else "—"
                programs.append((name, version, maintainer, "dpkg"))
            return sorted(programs, key=lambda x: x[0].lower())
    except FileNotFoundError:
        pass
    try:
        result = subprocess.run(
            ["rpm", "-qa", "--queryformat", "%{NAME}\t%{VERSION}\t%{VENDOR}\n"],
            capture_output=True, text=True
        )
        if result.returncode == 0:
            for line in result.stdout.splitlines():
                parts = line.split("\t")
                name = parts[0] if parts else "—"
                version = parts[1] if len(parts) > 1 else "—"
                vendor = parts[2] if len(parts) > 2 else "—"
                programs.append((name, version, vendor, "rpm"))
            return sorted(programs, key=lambda x: x[0].lower())
    except FileNotFoundError:
        pass
    print("Aviso: gerenciador de pacotes nao encontrado (dpkg/rpm).")
    return programs


# ─────────────────────────────────────────────
#  4. DISPATCHER
# ─────────────────────────────────────────────

def collect_programs():
    os_name = platform.system()
    print(f"Sistema detectado: {os_name} {platform.release()}\n")
    if os_name == "Windows":
        return get_programs_windows()
    elif os_name == "Darwin":
        return get_programs_macos()
    elif os_name == "Linux":
        return get_programs_linux()
    else:
        print(f"Sistema '{os_name}' nao suportado.")
        sys.exit(1)


# ─────────────────────────────────────────────
#  5. GERAÇÃO DO PDF
# ─────────────────────────────────────────────

SOURCE_COLORS = {
    "Microsoft Store / UWP":        colors.HexColor("#dbeafe"),
    "winget":                        colors.HexColor("#dcfce7"),
    "Programa Tradicional":          colors.white,
    "Programa Tradicional (usuario)":colors.HexColor("#fef9c3"),
    "Homebrew":                      colors.HexColor("#f3e8ff"),
    "/Applications":                 colors.white,
    "dpkg":                          colors.white,
    "rpm":                           colors.HexColor("#fce7f3"),
}


def gerar_pdf(programs: list, output_path: str = "programas_instalados.pdf"):
    doc = SimpleDocTemplate(
        output_path,
        pagesize=A4,
        rightMargin=1.5 * cm,
        leftMargin=1.5 * cm,
        topMargin=2 * cm,
        bottomMargin=2 * cm,
    )

    styles = getSampleStyleSheet()

    style_title = ParagraphStyle(
        "CustomTitle", parent=styles["Title"],
        fontSize=20, textColor=colors.HexColor("#1a1a2e"), spaceAfter=4,
    )
    style_subtitle = ParagraphStyle(
        "Subtitle", parent=styles["Normal"],
        fontSize=10, textColor=colors.HexColor("#555555"), spaceAfter=2,
    )
    style_info = ParagraphStyle(
        "Info", parent=styles["Normal"],
        fontSize=9, textColor=colors.HexColor("#333333"),
    )
    cell_style = ParagraphStyle(
        "Cell", parent=styles["Normal"],
        fontSize=7.5, leading=10,
    )
    legend_style = ParagraphStyle(
        "Legend", parent=styles["Normal"],
        fontSize=8, leading=12,
    )

    story = []

    # Cabecalho
    story.append(Paragraph("Relatorio de Programas Instalados", style_title))
    story.append(Paragraph(
        f"Gerado em: {datetime.now().strftime('%d/%m/%Y as %H:%M:%S')}",
        style_subtitle
    ))
    story.append(Paragraph(
        f"Sistema: {platform.system()} {platform.release()}  |  "
        f"Maquina: {platform.node()}  |  "
        f"Total: {len(programs)} programas",
        style_info
    ))
    story.append(Spacer(1, 0.3 * cm))
    story.append(HRFlowable(width="100%", thickness=1.5, color=colors.HexColor("#1a1a2e")))
    story.append(Spacer(1, 0.3 * cm))

    # Legenda
    legend_items = [
        ("Programa Tradicional",          colors.white),
        ("Microsoft Store / UWP",         colors.HexColor("#dbeafe")),
        ("winget",                         colors.HexColor("#dcfce7")),
        ("Programa Tradicional (usuario)", colors.HexColor("#fef9c3")),
    ]
    legend_data = [[
        Table(
            [[Paragraph(f"  {label}  ", legend_style)]],
            style=TableStyle([
                ("BACKGROUND",   (0, 0), (-1, -1), bg),
                ("BOX",          (0, 0), (-1, -1), 0.5, colors.grey),
                ("TOPPADDING",   (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING",(0, 0), (-1, -1), 2),
            ])
        )
        for label, bg in legend_items
    ]]
    legend_table = Table(legend_data, hAlign="LEFT")
    story.append(Paragraph("<b>Legenda:</b>", legend_style))
    story.append(Spacer(1, 0.15 * cm))
    story.append(legend_table)
    story.append(Spacer(1, 0.4 * cm))

    # Tabela principal
    col_widths = [7.5 * cm, 3 * cm, 4.5 * cm, 3 * cm]

    header = [
        Paragraph("<b>Nome do Programa</b>", styles["Normal"]),
        Paragraph("<b>Versao</b>", styles["Normal"]),
        Paragraph("<b>Fabricante / Mantenedor</b>", styles["Normal"]),
        Paragraph("<b>Origem</b>", styles["Normal"]),
    ]

    table_data = [header]
    row_bg_colors = [colors.HexColor("#1a1a2e")]

    for name, version, publisher, source in programs:
        name_p      = Paragraph(str(name)[:90],      cell_style)
        version_p   = Paragraph(str(version)[:30],   cell_style)
        publisher_p = Paragraph(str(publisher)[:60], cell_style)
        source_p    = Paragraph(str(source)[:40],    cell_style)
        table_data.append([name_p, version_p, publisher_p, source_p])
        row_bg_colors.append(SOURCE_COLORS.get(source, colors.white))

    table_style_cmds = [
        ("BACKGROUND",   (0, 0), (-1, 0), colors.HexColor("#1a1a2e")),
        ("TEXTCOLOR",    (0, 0), (-1, 0), colors.white),
        ("FONTNAME",     (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE",     (0, 0), (-1, 0), 9),
        ("BOTTOMPADDING",(0, 0), (-1, 0), 6),
        ("TOPPADDING",   (0, 0), (-1, 0), 6),
        ("GRID",         (0, 0), (-1, -1), 0.4, colors.HexColor("#cccccc")),
        ("BOX",          (0, 0), (-1, -1), 1,   colors.HexColor("#1a1a2e")),
        ("VALIGN",       (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING",   (0, 1), (-1, -1), 3),
        ("BOTTOMPADDING",(0, 1), (-1, -1), 3),
        ("LEFTPADDING",  (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    for idx, bg in enumerate(row_bg_colors[1:], start=1):
        table_style_cmds.append(("BACKGROUND", (0, idx), (-1, idx), bg))

    table = Table(table_data, colWidths=col_widths, repeatRows=1)
    table.setStyle(TableStyle(table_style_cmds))
    story.append(table)

    # Rodape
    story.append(Spacer(1, 0.5 * cm))
    story.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#aaaaaa")))
    story.append(Spacer(1, 0.2 * cm))
    story.append(Paragraph(
        f"Gerado por listar_programas.py  •  {len(programs)} programas listados",
        ParagraphStyle("Footer", parent=styles["Normal"],
                       fontSize=7, textColor=colors.grey, alignment=1)
    ))

    doc.build(story)
    print(f"\nPDF gerado com sucesso: {output_path}")
    print(f"Total de programas encontrados: {len(programs)}")


# ─────────────────────────────────────────────
#  6. MAIN
# ─────────────────────────────────────────────

if __name__ == "__main__":
    output_file = sys.argv[1] if len(sys.argv) > 1 else "programas_instalados.pdf"

    print("Coletando lista de programas instalados...")
    programs = collect_programs()

    if not programs:
        print("Nenhum programa encontrado.")
        sys.exit(0)

    print(f"\n{len(programs)} programas encontrados. Gerando PDF...")
    gerar_pdf(programs, output_file)
