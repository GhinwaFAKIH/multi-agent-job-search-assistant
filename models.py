from pydantic import BaseModel, Field

class Match(BaseModel):
    technical: int = Field(ge=0, le=40)
    specialization: int = Field(ge=0, le=25)
    education: int = Field(ge=0, le=15)
    experience: int = Field(ge=0, le=10)
    location: int = Field(ge=0, le=10)
    evidence: str = Field(min_length=30)
    gaps: str
    language: str = Field(pattern="^(fr|en)$")

    @property
    def score(self):
        return self.technical + self.specialization + self.education + self.experience + self.location
