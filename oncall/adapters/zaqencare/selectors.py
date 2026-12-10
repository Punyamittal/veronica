"""ZaqenCare page selectors: ALL PLACEHOLDERS.

We have not seen ZC's HTML yet. The labels below come from the training
recording (Daily Schedule, Unavail. tab, Add Shift, Cancel Shift, Edit All
Times, Confirm), so text/role selectors are a reasonable start, but each one
must be checked against the real app. Record real ones with:

    python -m oncall zc-codegen

Keeping every selector in this one file means a ZC UI change is a one-file fix.
"""

# Navigation
NAV_SCHEDULE = "text=Schedule"
NAV_DAILY_SCHEDULE = "text=Daily Schedule"
DATE_PICKER_INPUT = "input[type=date]"            # TODO: confirm
PROGRAM_FILTER = "select[name=program]"           # TODO: confirm (Outreach filter)

# A shift / booking tile on the Daily Schedule. Formatted with .format(name=...)
SHIFT_TILE_FOR_EMPLOYEE = "[data-employee='{name}']"   # TODO: confirm
BOOKING_TILE_FOR_CLIENT = "[data-client='{name}']"     # TODO: confirm
ALL_BOOKING_TILES = ".shift-tile"                      # TODO: confirm

# Unavailability dialog (Workflow A step 3)
UNAVAIL_TAB = "text=Unavail."
UNAVAIL_TYPE = "select[name=type]"                # TODO: confirm (Sick Paid / Sick Unpaid ...)
UNAVAIL_START_DATE = "input[name=startDate]"      # TODO: confirm
UNAVAIL_END_DATE = "input[name=endDate]"          # TODO: confirm
UNAVAIL_FROM = "input[name=from]"                 # TODO: confirm
UNAVAIL_TO = "input[name=to]"                     # TODO: confirm
AFFECTED_SHIFT_TEXT = "text=shift will be affected"
CONFIRM_BUTTON = "role=button[name='Confirm']"

# Add Shift (Workflow C step 3)
ADD_SHIFT_BUTTON = "text=Add Shift"
ADD_SHIFT_CLIENT = "input[name=client]"           # TODO: confirm
ADD_SHIFT_START = "input[name=start]"             # TODO: confirm
ADD_SHIFT_END = "input[name=end]"                 # TODO: confirm
SAVE_BUTTON = "role=button[name='Save']"

# Assign / edit / cancel
ASSIGN_EMPLOYEE_INPUT = "input[name=employee]"    # TODO: confirm
EDIT_ALL_TIMES = "text=Edit All Times"
CANCEL_SHIFT = "text=Cancel Shift"
CANCEL_STATUS = "select[name=status]"             # TODO: confirm
CANCEL_REASON = "select[name=reason]"             # TODO: confirm (required field)
