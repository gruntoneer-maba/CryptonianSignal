"""Contract facts and round-number fixtures shared by the tests."""
from cryptonian.contracts import ContractSpec

BTC = ContractSpec("BIP-20DEC30-CDE", "BTC", size=0.01, tick=5.0)
ETH = ContractSpec("ETP-20DEC30-CDE", "ETH", size=0.1, tick=0.5)
XLM = ContractSpec("XLM-26JUN26-CDE", "XLM", size=5000.0, tick=0.00001)
