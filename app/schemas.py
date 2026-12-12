from datetime import timezone
from pydantic import BaseModel, ConfigDict, Field, AwareDatetime, field_validator, model_validator


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Register(Input):
    username: str = Field(min_length=3, max_length=50, pattern=r'^[a-z0-9_]+$')
    password: str = Field(min_length=10, max_length=128)

    @field_validator('username', mode='before')
    @classmethod
    def normalize(cls, value):
        return value.strip().lower() if isinstance(value, str) else value


class MerchantCreate(Register):
    shop_id: int = Field(gt=0)


class ShopCreate(Input):
    name: str = Field(min_length=1, max_length=100)
    branch: str = Field(min_length=1, max_length=100)
    address: str = Field(min_length=1, max_length=200)
    district: str = Field(min_length=1, max_length=50)
    hours: str = Field(default='09:00–21:00', min_length=1, max_length=100)
    is_open: bool = True


class ShopUpdate(Input):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    branch: str | None = Field(default=None, min_length=1, max_length=100)
    address: str | None = Field(default=None, min_length=1, max_length=200)
    district: str | None = Field(default=None, min_length=1, max_length=50)
    hours: str | None = Field(default=None, min_length=1, max_length=100)
    is_open: bool | None = None

    @model_validator(mode='after')
    def no_null_or_empty_patch(self):
        if not self.model_fields_set or any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError('Supply at least one non-null shop field')
        return self


class CouponCreate(Input):
    title: str = Field(min_length=1, max_length=150)
    quantity: int = Field(ge=1, le=100000)
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    use_starts_at: AwareDatetime
    use_ends_at: AwareDatetime

    @model_validator(mode='after')
    def valid_windows(self):
        for key in ['starts_at', 'ends_at', 'use_starts_at', 'use_ends_at']:
            setattr(self, key, getattr(self, key).astimezone(timezone.utc).replace(microsecond=0))
        if not (self.starts_at < self.ends_at <= self.use_ends_at and self.use_starts_at < self.use_ends_at):
            raise ValueError('Invalid claim/use window or claim end after use end')
        return self


class Redeem(Input):
    code: str = Field(min_length=20, max_length=150)
