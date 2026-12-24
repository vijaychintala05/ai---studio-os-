"""GST state codes and names, as the invoice form lists them (static/sales.js SALES_STATES)."""
from __future__ import annotations

STATE_NAMES = {
    '01': 'Jammu and Kashmir', '02': 'Himachal Pradesh', '03': 'Punjab', '04': 'Chandigarh',
    '05': 'Uttarakhand', '06': 'Haryana', '07': 'Delhi', '08': 'Rajasthan',
    '09': 'Uttar Pradesh', '10': 'Bihar', '11': 'Sikkim', '12': 'Arunachal Pradesh',
    '13': 'Nagaland', '14': 'Manipur', '15': 'Mizoram', '16': 'Tripura',
    '17': 'Meghalaya', '18': 'Assam', '19': 'West Bengal', '20': 'Jharkhand',
    '21': 'Odisha', '22': 'Chhattisgarh', '23': 'Madhya Pradesh', '24': 'Gujarat',
    '26': 'Dadra and Nagar Haveli and Daman and Diu', '27': 'Maharashtra', '29': 'Karnataka',
    '30': 'Goa', '31': 'Lakshadweep', '32': 'Kerala', '33': 'Tamil Nadu', '34': 'Puducherry',
    '35': 'Andaman and Nicobar Islands', '36': 'Telangana', '37': 'Andhra Pradesh', '38': 'Ladakh',
}


# Also printed on real GSTINs: Daman and Diu and Andhra Pradesh before they changed, abroad, other territory, central.
_OTHER_CODES = ('25', '28', '96', '97', '99')


def is_state_code(code: str) -> bool:
    return code in STATE_NAMES or code in _OTHER_CODES


def place_label(code: str) -> str:
    """'Karnataka (29)', the way invoices write their place of supply."""
    return f'{STATE_NAMES.get(code, "State")} ({code})'[:40]
