"""Five-field cron and fixed schedules in Beijing time."""

import calendar
from datetime import datetime, timedelta, timezone


CHINA = timezone(timedelta(hours=8))
REPEAT = {"once": 0, "minutely": 60, "hourly": 3600, "daily": 86400, "weekly": 604800}
MONTHS = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()
WEEKDAYS = "SUN MON TUE WED THU FRI SAT".split()


def parse_field(raw, label, minimum, maximum, names=()):
    def number(token):
        if token.upper() in names:
            return names.index(token.upper()) + minimum
        if token.isascii() and token.isdecimal() and minimum <= int(token) <= maximum:
            return int(token)
        raise ValueError(f"Cron 的{label}应在 {minimum} 到 {maximum} 之间。")

    values = set()
    for item in raw.split(","):
        span, separator, stride = item.partition("/")
        step = 1
        if separator:
            if not stride.isascii() or not stride.isdecimal() or int(stride) < 1:
                raise ValueError(f"Cron 的{label}步长应为正整数。")
            step = int(stride)
        if span == "*":
            first, last = minimum, maximum
        elif "-" in span:
            start, end = span.split("-", 1)
            first, last = number(start), number(end)
        else:
            first = number(span)
            last = maximum if separator else first
        if last < first:
            raise ValueError(f"Cron 的{label}范围应从小到大。")
        values.update(range(first, last + 1, step))
    return sorted(values)


class Cron:
    def __init__(self, expression):
        fields = expression.split()
        if len(fields) != 5:
            raise ValueError("Cron 请按「分 时 日 月 周」填写五项，例如 0 9 * * 1-5。")
        minute, hour, day, month, weekday = fields
        self.minutes = parse_field(minute, "分钟", 0, 59)
        self.hours = parse_field(hour, "小时", 0, 23)
        self.days = parse_field(day, "日期", 1, 31)
        self.months = parse_field(month, "月份", 1, 12, MONTHS)
        self.weekdays = {n % 7 for n in parse_field(weekday, "星期", 0, 7, WEEKDAYS)}
        self.either_day = not (day.startswith("*") or weekday.startswith("*"))

    def matches_date(self, date):
        if date.month not in self.months:
            return False
        day = date.day in self.days
        weekday = date.isoweekday() % 7 in self.weekdays
        return (day or weekday) if self.either_day else (day and weekday)

    def matching_dates(self, start):
        # Weekdays and month lengths repeat after a Gregorian 400-year cycle.
        for year in range(start.year, min(start.year + 401, 10000)):
            for month in self.months:
                if year == start.year and month < start.month:
                    continue
                last = calendar.monthrange(year, month)[1]
                days = range(1, last + 1) if self.either_day else self.days
                for day in days:
                    if day > last:
                        continue
                    date = datetime(year, month, day, tzinfo=CHINA)
                    if date.date() >= start.date() and self.matches_date(date):
                        yield date

    def after(self, timestamp):
        start = datetime.fromtimestamp(timestamp, CHINA)
        for day in self.matching_dates(start):
            for hour in self.hours:
                if day.date() == start.date() and hour < start.hour:
                    continue
                for minute in self.minutes:
                    candidate = day.replace(hour=hour, minute=minute)
                    if candidate > start:
                        return int(candidate.timestamp())
        raise ValueError("Cron 没有可执行的日期，请检查月份和日期。")


def parse_time(raw):
    if raw == "now":
        return int(datetime.now().timestamp())
    try:
        dt = datetime.strptime(raw, "%Y-%m-%d %H:%M").replace(tzinfo=CHINA)
    except ValueError as error:
        raise ValueError("时间格式为 YYYY-MM-DD HH:MM（北京时间），或填写 now") from error
    if dt < datetime.now(CHINA):
        raise ValueError("发送时间已过，请选择未来时间或「尽快发送」。")
    return int(dt.timestamp())


def schedule_start(time, repeat, cron=""):
    if repeat == "cron":
        return Cron(cron).after(datetime.now().timestamp()), 0, " ".join(cron.split())
    due = parse_time(time)
    if repeat == "monthly":
        first = datetime.fromtimestamp(due, CHINA)
        return due, 0, f"{first.minute} {first.hour} {first.day} * *"
    return due, REPEAT[repeat], ""


def next_due(due, interval, cron, now):
    if cron:
        return Cron(cron).after(max(now, due))
    if interval:
        return due + (max(0, now - due) // interval + 1) * interval
    return None
