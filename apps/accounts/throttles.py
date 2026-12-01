from rest_framework.throttling import AnonRateThrottle, UserRateThrottle


class OtpRequestThrottle(UserRateThrottle):
    scope = "otp_request"


class OtpVerifyThrottle(UserRateThrottle):
    scope = "otp_verify"


class RegisterThrottle(AnonRateThrottle):
    scope = "register"
