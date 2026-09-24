import os

SANDBOX_DIR = "level3_sandbox"

# requirements.txt
reqs = """fastapi==0.110.0
uvicorn==0.28.0
pydantic==2.6.4
pyjwt==2.8.0
passlib==1.7.4
bcrypt==4.1.2
pytest==8.1.1
httpx==0.27.0
"""
with open(os.path.join(SANDBOX_DIR, "requirements.txt"), "w", encoding="utf-8") as f:
    f.write(reqs)

# app.py
app_code = '''import os
from datetime import datetime, timedelta
from typing import Optional
from fastapi import FastAPI, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from pydantic import BaseModel, EmailStr
import jwt
from passlib.context import CryptContext

SECRET_KEY = "supersecretkeyforjwt"
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 30

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="token")

app = FastAPI(title="Level3 Sandbox API", version="1.0.0")

# Base de datos en memoria simulada
fake_users_db = {}

class UserCreate(BaseModel):
    username: str
    email: EmailStr
    password: str

class UserResponse(BaseModel):
    username: str
    email: str

class Token(BaseModel):
    access_token: str
    token_type: str

class Item(BaseModel):
    name: str
    description: Optional[str] = None
    price: float

def verify_password(plain_password, hashed_password):
    return pwd_context.verify(plain_password, hashed_password)

def get_password_hash(password):
    return pwd_context.hash(password)

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    to_encode = data.copy()
    expire = datetime.utcnow() + (expires_delta or timedelta(minutes=15))
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

@app.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register(user: UserCreate):
    if user.username in fake_users_db:
        raise HTTPException(status_code=400, detail="Username already registered")
    hashed_password = get_password_hash(user.password)
    fake_users_db[user.username] = {
        "username": user.username,
        "email": user.email,
        "hashed_password": hashed_password
    }
    return UserResponse(username=user.username, email=user.email)

@app.post("/token", response_model=Token)
def login_for_access_token(form_data: OAuth2PasswordRequestForm = Depends()):
    user = fake_users_db.get(form_data.username)
    if not user or not verify_password(form_data.password, user["hashed_password"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        data={"sub": user["username"]}, expires_delta=access_token_expires
    )
    return {"access_token": access_token, "token_type": "bearer"}

async def get_current_user(token: str = Depends(oauth2_scheme)):
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username: str = payload.get("sub")
        if username is None:
            raise credentials_exception
    except jwt.PyJWTError:
        raise credentials_exception
    user = fake_users_db.get(username)
    if user is None:
        raise credentials_exception
    return user

@app.get("/users/me", response_model=UserResponse)
def read_users_me(current_user: dict = Depends(get_current_user)):
    return UserResponse(username=current_user["username"], email=current_user["email"])

@app.post("/items/", status_code=status.HTTP_201_CREATED)
def create_item(item: Item, current_user: dict = Depends(get_current_user)):
    # Error deliberado inicial en lógica de precio negativo o similar para pruebas
    if item.price < 0:
        raise HTTPException(status_code=400, detail="Price cannot be negative")
    return {"item": item, "owner": current_user["username"]}
'''

with open(os.path.join(SANDBOX_DIR, "app.py"), "w", encoding="utf-8") as f:
    f.write(app_code)

print("Archivos de la aplicación FastAPI creados correctamente.")
