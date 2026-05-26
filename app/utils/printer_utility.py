import os
import re
import sys
import tempfile
import subprocess
from typing import List, Dict, Any, Optional, Tuple

# Try to import Windows printing dependencies conditionally
try:
    import win32print
    import win32ui
    import win32con
    import win32api
    HAS_WIN32 = True
except ImportError:
    HAS_WIN32 = False


class PrinterUtility:
    """
    Highly portable, self-contained printing utility for Python applications.
    Supports system printer listing and silent GDI/RAW thermal printing.
    """

    @staticmethod
    def is_windows() -> bool:
        """Check if the operating system is Windows."""
        return sys.platform.startswith('win')

    @staticmethod
    def list_printers() -> List[Dict[str, Any]]:
        """
        List all available printers on the system.
        Supports Windows (via win32print) and macOS/Linux (via cups/lpstat).
        """
        if PrinterUtility.is_windows():
            if not HAS_WIN32:
                print("Warning: win32print is missing. Run 'pip install pywin32' to enable Windows printer listing.")
                return []
            try:
                # PRINTER_ENUM_LOCAL | PRINTER_ENUM_CONNECTIONS gives local and network printers
                printers = win32print.EnumPrinters(win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS)
                default_printer = win32print.GetDefaultPrinter()
                return [
                    {
                        "name": p[2],
                        "description": p[1],
                        "is_default": p[2] == default_printer,
                        "status": 0
                    }
                    for p in printers
                ]
            except Exception as e:
                print(f"Error listing Windows printers: {e}")
                return []
        else:
            # macOS/Linux printer listing using lpstat command
            try:
                output = subprocess.check_output(['lpstat', '-a'], stderr=subprocess.DEVNULL).decode('utf-8')
                printers = []
                # Find default printer if any
                default_printer = ""
                try:
                    default_output = subprocess.check_output(['lpstat', '-d'], stderr=subprocess.DEVNULL).decode('utf-8')
                    default_match = re.search(r'system default destination:\s*([^\n\s]+)', default_output)
                    if default_match:
                        default_printer = default_match.group(1)
                except Exception:
                    pass

                for line in output.splitlines():
                    if line.strip():
                        parts = line.split(' accepting requests since ')
                        if parts:
                            name = parts[0].strip()
                            printers.append({
                                "name": name,
                                "description": f"Unix CUPS printer: {name}",
                                "is_default": name == default_printer,
                                "status": 0
                            })
                return printers
            except Exception as e:
                print(f"Error listing Unix printers via lpstat: {e}")
                return []

    @staticmethod
    def get_default_printer() -> Optional[str]:
        """Retrieve the system's default printer name."""
        if PrinterUtility.is_windows() and HAS_WIN32:
            try:
                return win32print.GetDefaultPrinter()
            except Exception:
                return None
        else:
            printers = PrinterUtility.list_printers()
            for p in printers:
                if p.get("is_default"):
                    return p["name"]
            if printers:
                return printers[0]["name"]
            return None

    @staticmethod
    def parse_line_styles(line: str) -> Tuple[Any, Dict[str, Any]]:
        """
        Parse HTML-like styling tags from a single line of text.
        Supports:
          - <center>...</center>
          - <right>...</right>
          - <b>...</b> or <strong>...</strong>
          - <font face="Name" size="N">...</font>
          - <left>...</left><right>...</right> (split line layout)
        Returns: (clean_content_or_tuple, style_dict)
        """
        style = {
            "bold": False,
            "align": "left",
            "size": -18,
            "face": "Courier New",
            "split": False
        }

        # 1. Parse bold
        if "<b>" in line or "</b>" in line:
            style["bold"] = True
            line = line.replace("<b>", "").replace("</b>", "")
        if "<strong>" in line or "</strong>" in line:
            style["bold"] = True
            line = line.replace("<strong>", "").replace("</strong>", "")

        # 2. Parse Font Face and Size
        font_match = re.search(r'<font([^>]*)>', line)
        if font_match:
            attrs = font_match.group(1)
            face_match = re.search(r'face=["\']([^"\']+)["\']', attrs)
            if face_match:
                style["face"] = face_match.group(1)

            size_match = re.search(r'size=["\']([^"\']+)["\']', attrs)
            if size_match:
                try:
                    style["size"] = int(size_match.group(1))
                except ValueError:
                    pass
            line = re.sub(r'<font[^>]*>', '', line)
            line = line.replace("</font>", "")

        # 3. Parse Split Columns Layout
        split_match = re.match(r'<left>(.*?)</left><right>(.*?)</right>', line)
        if split_match:
            style["split"] = True
            left_text = split_match.group(1)
            right_text = split_match.group(2)
            return (left_text, right_text), style

        # 4. Parse Alignment (if not a split line)
        if "<center>" in line or "</center>" in line:
            style["align"] = "center"
            line = line.replace("<center>", "").replace("</center>", "")

        if "<right>" in line or "</right>" in line:
            style["align"] = "right"
            line = line.replace("<right>", "").replace("</right>", "")

        return line, style

    @staticmethod
    def print_text(printer_name: str, text: str, job_name: str = "Receipt", cut_paper: bool = True) -> bool:
        """
        Send raw or GDI-formatted text to a system printer.
        Implements high-fidelity GDI rendering with full style-tag parsing on Windows,
        and falls back gracefully to RAW/Unix lpr commands.
        """
        if not printer_name:
            default_p = PrinterUtility.get_default_printer()
            if not default_p:
                print("Error: No printers found on the system.")
                return False
            printer_name = default_p

        # 1. Windows Native GDI/RAW Implementation
        if PrinterUtility.is_windows():
            if not HAS_WIN32:
                print("Error: win32print/win32ui are missing. Install pywin32 to print on Windows.")
                return False
            
            try:
                # Create a Device Context for the printer
                hdc = win32ui.CreateDC()
                hdc.CreatePrinterDC(printer_name)

                try:
                    hdc.StartDoc(job_name)
                    hdc.StartPage()

                    # Get printer physical page width
                    page_width = hdc.GetDeviceCaps(win32con.HORZRES)
                    if not page_width or page_width < 100:
                        page_width = 576  # Default 80mm thermal width at 203 DPI
                    elif page_width > 1200:
                        page_width = 576  # Clamp virtual driver overflows

                    lines = text.splitlines()
                    
                    # Detect styled tags
                    has_tags = any(tag in text for tag in [
                        "<center>", "<left>", "<right>", "<b>", "<strong>", "<font>",
                        "</center>", "</left>", "</right>", "</b>", "<strong>", "</font>"
                    ])

                    if not has_tags:
                        # Standard plain-text print
                        font = None
                        for font_face in ["Arial", "Lucida Console", "Courier New"]:
                            try:
                                font = win32ui.CreateFont({
                                    "name": font_face,
                                    "height": 28,
                                    "weight": 400,
                                })
                                break
                            except Exception:
                                continue
                        
                        if font:
                            hdc.SelectObject(font)
                        
                        y_pos = 50
                        for line in lines:
                            hdc.TextOut(50, y_pos, line)
                            y_pos += 30
                    else:
                        # Styled receipt text printing
                        font_cache = {}

                        def get_font(face: str, size: int, bold: bool):
                            if face == "Courier New":
                                face = "Lucida Console"  # Crisp monospace display
                            key = (face, size, bold)
                            if key not in font_cache:
                                font_cache[key] = win32ui.CreateFont({
                                    "name": face,
                                    "height": size,
                                    "weight": win32con.FW_BOLD if bold else win32con.FW_NORMAL,
                                })
                            return font_cache[key]

                        y = 40
                        safe_margin = 35

                        for raw_line in lines:
                            content, style = PrinterUtility.parse_line_styles(raw_line)
                            font = get_font(style["face"], style["size"], style["bold"])
                            hdc.SelectObject(font)

                            if style["split"]:
                                # Split Layout: Left Text + Right Text on same line
                                left_text, right_text = content
                                hdc.TextOut(safe_margin, y, left_text)

                                r_width, text_height = hdc.GetTextExtent(right_text)
                                x_right = max(safe_margin, page_width - r_width - safe_margin)
                                hdc.TextOut(x_right, y, right_text)
                                line_height = max(30, text_height + 8)
                            else:
                                # Normal Layout: Left, Center, or Right
                                text_width, text_height = hdc.GetTextExtent(content if content else " ")
                                if style["align"] == "center":
                                    x = max(safe_margin, (page_width - text_width) // 2)
                                elif style["align"] == "right":
                                    x = max(safe_margin, page_width - text_width - safe_margin)
                                else:
                                    x = safe_margin

                                hdc.TextOut(x, y, content)
                                line_height = max(30, text_height + 8)

                            y += line_height

                    hdc.EndPage()
                    hdc.EndDoc()
                finally:
                    hdc.DeleteDC()

                # Trigger ESC/POS hardware paper cut if requested
                if cut_paper:
                    try:
                        hPrinter = win32print.OpenPrinter(printer_name)
                        try:
                            win32print.StartDocPrinter(hPrinter, 1, ("Cut", None, "RAW"))
                            try:
                                win32print.StartPagePrinter(hPrinter)
                                # ESC/POS GS V 66 0 command
                                win32print.WritePrinter(hPrinter, b'\x1d\x56\x42\x00')
                                win32print.EndPagePrinter(hPrinter)
                            finally:
                                win32print.EndDocPrinter(hPrinter)
                        finally:
                            win32print.ClosePrinter(hPrinter)
                    except Exception as cut_err:
                        print(f"Error commanding hardware cutter: {cut_err}")

                return True

            except Exception as gdi_err:
                print(f"Windows GDI printing failed. Retrying in RAW mode: {gdi_err}")
                
                # RAW Spooler Fallback
                try:
                    hPrinter = win32print.OpenPrinter(printer_name)
                    try:
                        win32print.StartDocPrinter(hPrinter, 1, (job_name, None, "RAW"))
                        try:
                            win32print.StartPagePrinter(hPrinter)
                            # ESC @ (Initialize printer)
                            win32print.WritePrinter(hPrinter, b'\x1b\x40')
                            # Write body text
                            win32print.WritePrinter(hPrinter, text.encode('utf-8'))
                            # Cut command
                            if cut_paper:
                                win32print.WritePrinter(hPrinter, b'\x1d\x56\x42\x00')
                            win32print.EndPagePrinter(hPrinter)
                        finally:
                            win32print.EndDocPrinter(hPrinter)
                    finally:
                        win32print.ClosePrinter(hPrinter)
                    return True
                except Exception as raw_err:
                    print(f"RAW fallback printing failed: {raw_err}")
                    return False
        
        # 2. Unix (macOS / Linux) CLI Fallback
        else:
            try:
                # Strip XML/HTML-like formatting tags for clean command-line printing
                clean_text = re.sub(r'<[^>]+>', '', text)
                
                # Write receipt to a temporary text file
                with tempfile.NamedTemporaryFile(mode='w+', suffix='.txt', delete=False) as temp_file:
                    temp_file.write(clean_text)
                    temp_path = temp_file.name

                try:
                    # Run standard Unix lpr command spooled to the specific printer queue
                    cmd = ['lpr', '-P', printer_name, temp_path]
                    subprocess.run(cmd, check=True)
                    return True
                finally:
                    # Delete the temporary file
                    if os.path.exists(temp_path):
                        os.remove(temp_path)
            except Exception as unix_err:
                print(f"Unix lpr command print failed: {unix_err}")
                return False

    @staticmethod
    def generate_receipt_text(data: Dict[str, Any], paper_width: str = '80') -> str:
        """
        Formats structured receipt data into clean, aligned text using markup tags.
        Aligns text according to width rules (48 chars for 80mm, 32 chars for 58mm).
        """
        is_80 = paper_width == '80'
        width = 48 if is_80 else 32

        divider = "-" * width + "\n"
        double_divider = "=" * width + "\n"

        text = ""

        # Header Section
        header = data.get("header", {})
        biz_name = header.get("businessName", "Dine-Dash Restaurant").upper()
        text += f'<center><b><font face="Courier New" size="-36">{biz_name}</font></b></center>\n'

        if header.get("branchName"):
            text += f'<center><b><font face="Courier New" size="-28">{header["branchName"].upper()}</font></b></center>\n'

        addr = header.get("address")
        if addr:
            text += f'<center><font face="Courier New" size="-24">{addr}</font></center>\n'

        phone = header.get("phone")
        if phone:
            text += f'<center><font face="Courier New" size="-20">Tel: {phone}</font></center>\n'

        lic = header.get("license")
        if lic:
            text += f'<center><font face="Courier New" size="-20">Lic #: {lic}</font></center>\n'

        text += divider

        # Receipt Meta info
        receipt_id = data.get("receiptId", "0000")
        is_ret = data.get("status") == "return" or "RET" in str(receipt_id)
        invoice_label = "RETURN #:" if is_ret else "INVOICE #:"
        
        pay_type = data.get("paymentType", "CASH").upper()
        text += f'<left>{invoice_label} {receipt_id}</left><right>{pay_type}</right>\n'
        
        cashier = data.get("cashierName", "N/A")
        date_str = data.get("date", "N/A")
        text += f'<left>Cashier: {cashier}</left><right>{date_str}</right>\n'
        
        if data.get("customerName"):
            text += f'Customer: {data["customerName"]}\n'

        text += divider

        # Column Headers
        if is_80:
            text += "<b>" + "Item".ljust(24) + "Qty".rjust(6) + "Price".rjust(9) + "Total".rjust(9) + "</b>\n"
        else:
            text += "<b>" + "Item".ljust(12) + "Qty".rjust(5) + "Price".rjust(7) + "Total".rjust(8) + "</b>\n"

        text += divider

        # Items list
        items = data.get("items", [])
        for item in items:
            name = str(item.get("name", "")).upper()
            qty = f'{float(item.get("quantity", 0)):.0f}'
            price = f'{float(item.get("price", 0)):.2f}'
            total = f'{(float(item.get("price", 0)) * float(item.get("quantity", 0))):.2f}'

            if item.get("isReturn"):
                total = f"-{total}"

            if is_80:
                # 48 width: Item(24) Qty(6) Price(9) Total(9)
                item_col = name[:24].ljust(24)
                qty_col = qty.rjust(6)
                price_col = price.rjust(9)
                total_col = total.rjust(9)
                text += f"{item_col}{qty_col}{price_col}{total_col}\n"
            else:
                # 32 width: Item(12) Qty(5) Price(7) Total(8)
                item_col = name[:12].ljust(12)
                qty_col = qty.rjust(5)
                price_col = price.rjust(7)
                total_col = total.rjust(8)
                text += f"{item_col}{qty_col}{price_col}{total_col}\n"

        text += divider

        # Financial Summary
        subtotal = float(data.get("subtotal", 0))
        text += f'<left>Subtotal:</left><right>{subtotal:.2f}</right>\n'

        discount = float(data.get("discount", 0))
        if discount > 0:
            text += f'<left>Discount:</left><right>-{discount:.2f}</right>\n'

        text += double_divider

        total = float(data.get("total", 0))
        text += f'<b><font face="Courier New" size="-32"><left>GRAND TOTAL:</left><right>{total:.2f}</right></font></b>\n'
        
        text += double_divider

        if data.get("addToLedger"):
            text += '<center><b>POSTED TO CLIENT LEDGER</b></center>\n'
            text += f'<center><b>{total:.2f}</b></center>\n'
            text += '<center><b>*** PENDING PAYMENT ***</b></center>\n'
            text += divider

        # Footer
        footer_note = data.get("footerNote")
        if footer_note:
            text += "\n"
            for f_line in footer_note.splitlines():
                text += f'<center><font face="Courier New" size="-18">{f_line}</font></center>\n'

        text += '<center><font face="Courier New" size="-18">Powered by Dine-Dash POS</font></center>\n'

        # Feed vertical spacing for paper cutting
        text += "\n\n\n\n\n\n\n\n"
        
        return text

    @staticmethod
    def print_receipt(printer_name: str, data: Dict[str, Any], paper_width: str = '80', cut_paper: bool = True) -> bool:
        """
        High-level utility method to format structured data and execute a print spooled job.
        """
        receipt_text = PrinterUtility.generate_receipt_text(data, paper_width)
        return PrinterUtility.print_text(
            printer_name=printer_name,
            text=receipt_text,
            job_name=f"Receipt-{data.get('receiptId', '0000')}",
            cut_paper=cut_paper
        )
