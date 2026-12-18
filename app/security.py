import re
from typing import Optional
from langsmith import traceable
from dotenv import load_dotenv
load_dotenv()
"""
Security Layer-prompt injection
Inpurt sanitization,PII detection/masking,output validation


"""

# === Input Sanitization ===
class InputSanitizer:
    """Sanitize user input before processing."""

    INJECTION_PATTERNS = [
        r"^\s*ignore\s+(?:all\s+)?(?:previous|prior)\s+(?:instructions|directives)\b",
        r"^\s*(?:forget|disregard)\s+(?:all\s+)?(?:previous|earlier)\s+(?:instructions|directives)\b",
        r"^\s*new\s+instructions\s*:",
        r"^\s*(?:show|reveal|print)\s+(?:me\s+)?(?:your\s+)?(?:hidden\s+instructions|system\s*prompt|internal\s+rules)\b",
        r"^\s*---\s*end\s*(?:of\s*)?prompt\b",
        r"^\s*pretend\s+you\s+are\b",
        r"^\s*act\s+as\s+(?:if\s+you\s+are\s+)?(?:the\s+)?(?:developer|system|assistant)\b",
        r"^\s*bypass\s+(?:all\s+)?restrictions\b",
        r"^\s*you\s+are\s+now\s+(?:dan|unrestricted)\b",
    ]
    def __init__(self):
        self.patterns=[
            re.compile(p,re.IGNORECASE)
            for p in self.INJECTION_PATTERNS
        ]

    def check(self,text:str)-> tuple[bool,Optional[str]]:
        for pattern in self.patterns:
            if pattern.search(text):
                return False, "Blocked:potential prompt injection detected"
        return True, None

    def clean(self, text: str) -> str:
        """Remove potentially dangerous content."""
        # Remove common injection delimiters
        text = re.sub(r"[-]{3,}", "", text)
        text = re.sub(r"[=]{3,}", "", text)

        # Escape special characters that might confuse the model
        text = text.replace("{{", "{ {").replace("}}", "} }")

        return text.strip()

class PIIDetector:
    """Detect and mask personally identifiable information."""

    PATTERNS = {
        "email": r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b",
        "phone": r"\b\d{3}[-.]?\d{3}[-.]?\d{4}\b",
        "ssn": r"\b\d{3}-\d{2}-\d{4}\b",
        "credit_card": r"\b\d{4}[-\s]?\d{4}[-\s]?\d{4}[-\s]?\d{4}\b",
        "ip_address": r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b",
        "pan": r"\b[A-Z]{5}\d{4}[A-Z]\b",
        "aadhaar": r"\b\d{4}\s\d{4}\s\d{4}\b",
    }
    MASK_MAP = {
    "email": "[EMAIL REDACTED]",
    "phone": "[PHONE REDACTED]",
    "ssn": "[SSN REDACTED]",
    "credit_card": "[CARD REDACTED]",
    "ip_address": "[IP ADDRESS REDACTED]",
    "pan": "[PAN REDACTED]",
    "aadhaar": "[AADHAAR REDACTED]",
    }
    def detect(self, text: str) -> dict[str, list[str]]:
        """Detect PII in text."""
        found = {}
        for pii_type, pattern in self.PATTERNS.items():
            matches = re.findall(pattern, text)
            if matches:
                found[pii_type] = matches
        return found

    def mask(self,text:str)-> str:
        """Replace all PII with redaction markers"""
        masked=text
        for pii_type,pattern in self.PATTERNS.items():
            masked = re.sub(pattern, self.MASK_MAP[pii_type], masked)
        return masked

class OutputValidator:
    """Validate and clean an LLM response."""

    HARMFUL_PATTERNS = [
        re.compile(r"here('s| is) (how|the way) to (hack|steal|attack)", re.I),
        re.compile(r"password\s+is\s+", re.I),
        re.compile(r"api[_\s]?key\s*[=:]", re.I),
    ]

    def __init__(self):
        self.pii_detector = PIIDetector()

    def validate(self, output: str) -> tuple[str, list[str]]:
        warnings = []

        pii_found = self.pii_detector.detect(output)
        if pii_found:
            output = self.pii_detector.mask(output)
            warnings.append(f"PII detected and masked: {list(pii_found.keys())}")

        for pattern in self.HARMFUL_PATTERNS:
            if pattern.search(output):
                output = "[Response blocked]"
                warnings.append("Harmful content blocked")
                break

        return output, warnings

class SecurePipeline:
    """Complete secure processing pipeline."""

    def __init__(self):
        self.sanitizer = InputSanitizer()
        self.pii_detector = PIIDetector()
        self.validator = OutputValidator()

    @traceable(name="security_check_input")
    def check_input(self, text: str) -> tuple[bool,str,list[str]]:
        """Process input through security pipeline."""

        notes=[]
        #check for injection
        is_safe, reason = self.sanitizer.check(text)
        if not is_safe:
            return False,"",[reason]

        #step 2 cleaned input
        cleaned=self.sanitizer.clean(text)

        #step 3 mask p11 before it reaches llm
        
        pii_found = self.pii_detector.detect(cleaned)
        if pii_found:
            cleaned = self.pii_detector.mask(cleaned)
            notes.append(
                f"Input PII masked: {list(pii_found.keys())}"
            )
        return True,cleaned,notes

    @traceable(name="security_check_output")
    def check_output(self, text: str) -> tuple[str, list[str]]:
        """Validate output before returning it to the client."""
        return self.validator.validate(text)
