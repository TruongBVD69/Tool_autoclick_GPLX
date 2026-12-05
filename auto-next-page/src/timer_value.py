from dataclasses import dataclass


@dataclass(frozen=True)
class TimerValue:
    hours: int
    minutes: int
    seconds: int

    @property
    def is_zero(self) -> bool:
        return self.hours == 0 and self.minutes == 0 and self.seconds == 0

    def __str__(self) -> str:
        return f"{self.hours} giờ, {self.minutes} phút, {self.seconds} giây"
