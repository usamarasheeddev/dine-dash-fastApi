from fastapi import APIRouter, Depends, HTTPException
from typing import Dict, Any, List
from app.utils.printer_utility import PrinterUtility
from app.api import deps
from app.models.core import User

router = APIRouter()

@router.get("", response_model=List[Dict[str, Any]])
async def list_printers(
    current_user: User = Depends(deps.get_current_user)
):
    """
    List all printers available on the system.
    """
    try:
        printers = PrinterUtility.list_printers()
        return printers
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to list printers: {str(e)}")

@router.post("/print")
async def print_receipt_job(
    payload: Dict[str, Any],
    current_user: User = Depends(deps.get_current_user)
):
    """
    Spool a silent print job to a system printer.
    """
    printer_name = payload.get("printer_name")
    data = payload.get("data")
    paper_width = payload.get("paper_width", "80")
    cut_paper = payload.get("cut_paper", True)
    
    if not data:
        raise HTTPException(status_code=400, detail="Missing print data payload")
        
    try:
        success = PrinterUtility.print_receipt(
            printer_name=printer_name,
            data=data,
            paper_width=paper_width,
            cut_paper=cut_paper
        )
        if not success:
            raise HTTPException(status_code=500, detail="Print job failed in printer spooler")
        return {"status": "success", "message": "Print job spooled successfully"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Printing failed: {str(e)}")
